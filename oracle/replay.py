"""The replay (plan KTD18, U5): recompute every case's impact from the binding and the hand-written lineage, and
compare it with the hand-written expected impact. Standard library only, and it never sees the analyzer.

For each changed field the closure starts at the bound source columns and follows the lineage in dependency order.
A column of a node is reached when a reference in its edges is reached (a path is direct only when every hop is
direct) or when a reference in the node's rows is reached (indirect); `relation.#rows` is reached when any reference
in that relation's rows is. A generic test is reached when its attached column is. A node planted as unresolved
(case.json `override`) reaches nothing by column: it, and every node downstream of it by `depends_on`, is possibly
impacted, and the result is incomplete (exit 2).

Usage: python replay.py [--binding F] [--expected DIR] [--cases DIR]   (defaults: the oracle container's mounts)
Prints one JSON report and exits 0 only if every case matches.
"""

import json
import os
import sys

DIRECT, INDIRECT = "direct", "indirect"
RANK = {None: 0, INDIRECT: 1, DIRECT: 2}
DEFAULTS = {"binding": "/oracle/binding.json", "expected": "/oracle/expected", "cases": "/oracle/cases"}


def load(path):
    """A JSON file as plain values; a duplicate key is an error."""
    def pairs(items):
        keys = [key for key, _ in items]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate key")
        return dict(items)

    with open(path, "rb") as handle:
        return json.loads(handle.read().decode("utf-8"), object_pairs_hook=pairs)


def best(first, second):
    return first if RANK[first] >= RANK[second] else second


def compose(path_kind, edge_kind):
    """A path is direct only when every hop is."""
    return DIRECT if path_kind == DIRECT and edge_kind == DIRECT else INDIRECT


def relation_of(key):
    return key.split(":", 1)[1] if key.startswith("model:") else None


def topological(nodes):
    """Node keys in dependency order: a node comes after every node it reads. Raises on a cycle."""
    by_relation = {relation_of(key): key for key in nodes if relation_of(key)}
    order, state = [], {}

    def visit(key):
        if state.get(key) == "done":
            return
        if state.get(key) == "open":
            raise ValueError("cycle in depends_on")
        state[key] = "open"
        for rel in nodes[key]["depends_on"]:
            if rel in by_relation:
                visit(by_relation[rel])
        state[key] = "done"
        order.append(key)

    for key in sorted(nodes):
        visit(key)
    return order


def downstream(nodes, start):
    """Every node that reads `start` directly or through other nodes (by depends_on), not `start` itself."""
    found, frontier = set(), {start}
    while frontier:
        names = {relation_of(key) for key in frontier}
        frontier = {key for key, node in nodes.items() if key not in found and names & set(node["depends_on"])}
        found |= frontier
    return found


def reach_for_field(nodes, order, source_prefix, columns, override_key):
    """{reference: kind} reached from the bound source columns of one field, and the set of reached relations."""
    reached = {f"{source_prefix}.{column}": DIRECT for column in columns}
    for key in order:
        node = nodes[key]
        if "attached" in node or key == override_key:
            continue
        rows_hit = any(ref in reached for ref in node["rows"])
        name = relation_of(key)
        for column in node["columns"]:
            kind = INDIRECT if rows_hit else None
            for edge in node["edges"][column]:
                ref = edge.lstrip("~")
                if ref in reached:
                    kind = best(kind, compose(reached[ref], INDIRECT if edge.startswith("~") else DIRECT))
            if kind and name:
                reached[f"{name}.{column}"] = kind
            if kind:
                reached[f"{key}.{column}"] = kind
        if rows_hit and name:
            reached[f"{name}.#rows"] = INDIRECT
    return reached


def node_hits(nodes, reached):
    """{node key: {column: kind}} for every node that has a reached column (generic tests: the attached column)."""
    hits = {}
    for key, node in nodes.items():
        if "attached" in node:
            if node["attached"] in reached:
                hits[key] = {node["attached"].rsplit(".", 1)[1]: reached[node["attached"]]}
        else:
            found = {c: reached[f"{key}.{c}"] for c in node["columns"] if f"{key}.{c}" in reached}
            if found:
                hits[key] = found
    return hits


def impact(lineage, binding, case):
    """The case's result in the expected-impact shape (without engine_unresolved)."""
    nodes = lineage["nodes"]
    order = topological(nodes)
    source = binding["source"]
    prefix = f"{source['source_name']}.{source['table']}"
    override = (case.get("override") or {}).get("node")
    fields, not_landed = {}, []
    for field in case["changed_fields"]:
        bound = binding["fields"].get(field)
        if bound is None or bound == "not_landed":
            not_landed.append(field)
        else:
            fields[field] = bound
    per_node = {}
    possibly = set()
    for field, columns in sorted(fields.items()):
        reached = reach_for_field(nodes, order, prefix, columns, override)
        for key, found in node_hits(nodes, reached).items():
            for column, kind in found.items():
                per_node.setdefault(key, {}).setdefault(column, {})[field] = kind
        if override:
            relations = {ref.rsplit(".", 1)[0] for ref in reached}
            if set(nodes[override]["depends_on"]) & relations:
                possibly |= {override} | downstream(nodes, override)
    impacted = {}
    for key, found in per_node.items():
        groups = {}
        for column, by_field in found.items():
            label = ",".join(f"{f}={by_field[f]}" for f in sorted(by_field))
            groups.setdefault(label, []).append(column)
        impacted[key] = {label: sorted(cols) for label, cols in sorted(groups.items())}
    assumptions = {key: nodes[key]["assumptions"] for key in sorted(impacted) if nodes[key].get("assumptions")}
    complete = not possibly
    exit_code = 2 if not complete else (1 if impacted else 0)
    return {"impacted": impacted, "possibly_impacted": sorted(possibly), "complete": complete, "exit": exit_code,
            "not_landed": sorted(not_landed), "assumptions": assumptions}


def normal(groups):
    return {label: sorted(cols) for label, cols in groups.items()}


def compare(name, result, expected):
    """Differences between the replay and the hand-written expectation, as short statements (no content)."""
    problems = []
    for key in ("complete", "exit", "not_landed"):
        if result[key] != expected[key]:
            problems.append(f"{name}: {key} differs")
    if result["assumptions"] != expected["assumptions"]:
        problems.append(f"{name}: assumptions differ")
    if sorted(result["possibly_impacted"]) != sorted(expected["possibly_impacted"]):
        problems.append(f"{name}: possibly_impacted differs")
    got = {key: normal(groups) for key, groups in result["impacted"].items()}
    want = {key: normal(groups) for key, groups in expected["impacted"].items()}
    for key in sorted(set(got) | set(want)):
        if key not in want:
            problems.append(f"{name}: {key} is reached but not expected")
        elif key not in got:
            problems.append(f"{name}: {key} is expected but not reached")
        elif got[key] != want[key]:
            problems.append(f"{name}: {key} differs")
    return problems


def run(binding_path, expected_dir, cases_dir):
    """(problems, number of cases) for every case directory."""
    lineage = load(os.path.join(expected_dir, "lineage.json"))
    binding = load(binding_path)
    problems, count = [], 0
    for name in sorted(os.listdir(cases_dir)):
        folder = os.path.join(cases_dir, name)
        if not os.path.isdir(folder):
            continue
        count += 1
        case = load(os.path.join(folder, "case.json"))
        expected = load(os.path.join(folder, "expected-impact.json"))
        problems += compare(name, impact(lineage, binding, case), expected)
    return problems, count


def main(argv):
    paths = dict(DEFAULTS)
    args = list(argv)
    while args:
        flag = args.pop(0)
        if flag not in ("--binding", "--expected", "--cases") or not args:
            print("usage: replay.py [--binding F] [--expected DIR] [--cases DIR]", file=sys.stderr)
            return 2
        paths[flag[2:]] = args.pop(0)
    problems, count = run(paths["binding"], paths["expected"], paths["cases"])
    print(json.dumps({"cases": count, "problems": problems, "result": "passed" if not problems and count else "failed"},
                     indent=2))
    return 0 if not problems and count else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
