"""The impact closure (R7, R10, R14, KTD14): from changed fields to the nodes, columns and queries they reach.

Each changed field that lands in bound source columns is followed through the lineage: a column of a node is reached when
a reference in its edges is reached (a path is direct only when every hop is direct, and direct wins when a column is
reached by several paths) or when a reference in the node's row dependencies is (indirect). `relation.#rows` is reached
when a row dependency of that relation is. A generic test is reached when the column it tests is.

Honesty rule: whatever the lineage could not resolve is never read as "no impact". An unresolved node that reads a
reached relation, or the bound source, is possibly impacted in all its columns, and so is every node downstream of it; a
query whose relations cannot be told is on the path whenever a changed field lands. The result is then incomplete.
"""

from dataclasses import dataclass, field

from contract_impact.lineage import DIRECT, INDIRECT, RANK, ROWS

EXIT_NONE, EXIT_IMPACT, EXIT_INCOMPLETE = 0, 1, 2


@dataclass
class Impact:
    changed: list = field(default_factory=list)       # one entry per changed field
    impacted: dict = field(default_factory=dict)      # node key -> {"kind", "columns": {column: {field: kind}}}
    possibly: list = field(default_factory=list)      # node keys, sorted
    unresolved: list = field(default_factory=list)    # {"kind": "node"|"field", "id", "code", "on_impacted_path"}
    assumptions: list = field(default_factory=list)   # {"node", ...join entry} for the impacted nodes
    complete: bool = True
    exit_code: int = EXIT_NONE


def relation_name(key):
    return key.split(":", 1)[1] if key.startswith("model:") else key


def classify_fields(changes, binding):
    """The changed-field entries, and the unresolved fields (those on the path first), from the binding."""
    entries, unresolved, landed = [], [], {}
    for pointer, evidence in changes.fields.items():
        entry = {"field": pointer, "evidence": evidence}
        columns = binding.columns.get(pointer)
        if pointer in binding.unbound:
            entry["landing"] = "unresolved"
            unresolved.append({"kind": "field", "id": pointer, "code": "unbound_field", "on_impacted_path": True})
        elif columns is None:
            entry["landing"] = "not_landed"
        elif not binding.source_known:
            entry.update(landing="unresolved", columns=columns)
            unresolved.append({"kind": "field", "id": pointer, "code": "unknown_source", "on_impacted_path": True})
        else:
            entry.update(landing="columns", columns=columns)
            landed[pointer] = columns
        entries.append(entry)
    if changes.undeclared:
        entries.append({"field": "/*", "evidence": ["undeclared"], "landing": "undeclared"})
    for item in changes.unresolved:
        entries.append({"field": item["id"], "evidence": ["finding"], "landing": "unresolved"})
        unresolved.append({"kind": "field", "id": item["id"], "code": item["code"], "on_impacted_path": True})
    for pointer in binding.unbound:
        if pointer not in changes.fields:
            unresolved.append({"kind": "field", "id": pointer, "code": "unbound_field", "on_impacted_path": False})
    if not binding.source_known:
        for pointer, columns in binding.columns.items():
            if columns is not None and pointer not in changes.fields:
                unresolved.append({"kind": "field", "id": pointer, "code": "unknown_source", "on_impacted_path": False})
    return entries, unresolved, landed


def reach(order, results, source, columns):
    """{reference: kind} reached from one field's bound source columns, to a fixpoint (decision 0008, rule 6): a reference
    only ever gains rank, so the result does not depend on the order of `order` and a cycle terminates."""
    reached = {f"{source}.{column}": DIRECT for column in columns}

    def raise_to(ref, kind):
        if RANK[kind] > RANK.get(reached.get(ref), 0):
            reached[ref] = kind
            return True
        return False

    changed = True
    while changed:
        changed = False
        for key in order:
            lineage = results.get(key)
            if lineage is None or lineage.unresolved:
                continue
            name = relation_name(key) if key.startswith("model:") else None
            rows_hit = any(ref in reached for ref in lineage.rows)
            for column in lineage.columns:
                kind = INDIRECT if rows_hit else None
                for ref, edge_kind in lineage.edges[column].items():
                    if ref in reached:
                        path = DIRECT if reached[ref] == DIRECT and edge_kind == DIRECT else INDIRECT
                        kind = path if kind is None or RANK[path] > RANK[kind] else kind
                if kind:
                    changed |= raise_to(f"{key}.{column}", kind)
                    if name:
                        changed |= raise_to(f"{name}.{column}", kind)
            if rows_hit and name:
                changed |= raise_to(f"{name}.{ROWS}", INDIRECT)
    return reached


def node_hits(manifest, results, reached):
    """{node key: {column: kind}} for every node with a reached column; a generic test is its tested column."""
    hits = {}
    for key, node in manifest.nodes.items():
        if node.attached:
            target = manifest.nodes[node.attached[0]]
            ref = f"{target.name}.{node.attached[1]}"
            if ref in reached:
                hits[key] = {node.attached[1]: reached[ref]}
    for key, lineage in results.items():
        if lineage.unresolved:
            continue
        found = {c: reached[f"{key}.{c}"] for c in lineage.columns if f"{key}.{c}" in reached}
        if found:
            hits[key] = found
    return hits


NEVER_READ = ("unsupported_node", "not_compiled")


def dependencies(manifest, results):
    """{node key: set of relation names it reads, or None for "anything"} for every model, test and query (decision 0008).

    A node reads what the manifest says it depends on plus every relation its SQL names. SQL that was never read by design
    (a seed, snapshot, ephemeral model, an uncompiled node) reads only what dbt says. SQL whose relations cannot be told (it
    does not parse, or it names a relation that resolves to nothing known) reads anything."""
    found = {}
    for key, node in manifest.nodes.items():
        reads = {relation_name(d) for d in node.depends_on}
        lineage = results.get(key)
        if lineage is not None and lineage.unresolved not in NEVER_READ:
            reads = None if lineage.relations is None else reads | set(lineage.relations)
        found[key] = reads
    for key, lineage in results.items():
        if key.startswith("query:"):
            found[key] = None if lineage.relations is None else set(lineage.relations)
    return found


def compute(manifest, results, changes, binding):
    """The Impact of the changed fields over the lineage results (models, singular tests and queries by node key)."""
    entries, unresolved_fields, landed = classify_fields(changes, binding)
    order = [key for key in manifest.nodes if key in results] + sorted(k for k in results if k.startswith("query:"))
    per_node, reached_names = {}, set()
    for pointer, columns in sorted(landed.items()):
        reached = reach(order, results, binding.source, columns)
        reached_names |= {ref.rsplit(".", 1)[0] for ref in reached}
        for key, found in node_hits(manifest, results, reached).items():
            for column, kind in found.items():
                per_node.setdefault(key, {}).setdefault(column, {})[pointer] = kind
    if landed:
        reached_names.add(binding.source)
    deps = dependencies(manifest, results)
    possibly = set()
    grew = True
    while grew:
        grew = False
        names = reached_names | {relation_name(k) for k in possibly}
        for key, reads in deps.items():
            if key in possibly:
                continue
            unresolved = key in results and results[key].unresolved
            on_path = bool(landed) if reads is None else bool(reads & names)
            downstream = reads is not None and bool(reads & {relation_name(k) for k in possibly})
            if (unresolved and on_path) or downstream:
                possibly.add(key)
                grew = True
    unresolved = [{"kind": "node", "id": key, "code": lineage.unresolved, "on_impacted_path": key in possibly}
                  for key, lineage in sorted(results.items()) if lineage.unresolved]
    unresolved += sorted(unresolved_fields, key=lambda u: (not u["on_impacted_path"], u["id"], u["code"]))
    impacted = {key: {"kind": key.split(":", 1)[0], "columns": {c: dict(sorted(f.items())) for c, f in sorted(cols.items())}}
                for key, cols in sorted(per_node.items())}
    assumptions = sorted(({"node": key, **entry} for key in impacted if key in results for entry in results[key].assumptions),
                         key=lambda e: (e["node"], e["right"], e["relations"], e["left_keys"], e["right_keys"], e["read"]))
    complete = not any(u["on_impacted_path"] for u in unresolved)
    exit_code = EXIT_INCOMPLETE if not complete else EXIT_IMPACT if impacted else EXIT_NONE
    return Impact(changed=entries, impacted=impacted, possibly=sorted(possibly), unresolved=unresolved, assumptions=assumptions,
                  complete=complete, exit_code=exit_code)
