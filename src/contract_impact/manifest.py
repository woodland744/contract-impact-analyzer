"""A narrow, fail-closed reading of dbt's manifest (KTD7, KTD13): models, tests and sources, their compiled code,
the dependency graph, and an index from (schema, name) to the node or source that holds the relation.

Only schema v12 is read. Only these fields are read: node unique_id, name, resource_type, config.materialized,
compiled_code, depends_on.nodes, relation_name, test_metadata, attached_node and column_name, and for sources
source_name, name and relation_name. Everything else in the file is ignored, so run-to-run values never change a
report. The file goes through the toolkit's loader (no tags, duplicate keys, NaN or lone surrogates).
"""

import hashlib
import re
from dataclasses import dataclass, field

from data_contracts import parser

from contract_impact.errors import AnalysisError

ROLE = "manifest"
SCHEMA_V12 = "https://schemas.getdbt.com/dbt/manifest/v12.json"
# A manifest is a few hundred KB; the toolkit's contract-sized default limits are too small for it.
LIMITS = parser.Limits(max_bytes=32 * 1024 * 1024, max_depth=64)
QUOTED = re.compile(r'"((?:[^"]|"")*)"(?:\.|(?![\s\S]))')


@dataclass(frozen=True)
class Node:
    key: str                      # model:<name>, test:<name>, <resource_type>:<name>
    unique_id: str
    kind: str                     # model, test or the resource type of an unsupported node
    name: str
    relation: tuple | None        # (schema, name) of the relation the node builds, or None
    compiled_code: str | None
    depends_on: tuple             # node keys and source relation names, sorted
    attached: tuple | None        # generic test: (model key, column)
    unresolved: str | None        # not_compiled or unsupported_node, else None


@dataclass
class Manifest:
    nodes: dict                   # key -> Node, ordered so a node follows everything it reads
    sources: dict                 # "source_name.table" -> (schema, name) or None
    index: dict                   # (schema, name) -> [keys]
    compile_info: dict = field(default_factory=dict)
    sha256: str = ""              # of the manifest file's bytes

    def resolve(self, schema, name):
        """The key of the one node or source that builds relation schema.name, else None (R11, KTD13)."""
        keys = self.index.get((schema, name), [])
        return keys[0] if len(keys) == 1 else None


def malformed():
    return AnalysisError(ROLE, "manifest_malformed")


def unquote(relation_name):
    """(schema, name) of a relation_name such as "db"."schema"."name", the database ignored; None if it does not parse."""
    if not isinstance(relation_name, str):
        return None
    parts, position = [], 0
    while position < len(relation_name):
        match = QUOTED.match(relation_name, position)
        if match is None:
            return None
        parts.append(match.group(1).replace('""', '"'))
        position = match.end()
    return (parts[-2], parts[-1]) if len(parts) == 3 else None


def short_key(node):
    kind = node.get("resource_type")
    name = node.get("name")
    if not isinstance(kind, str) or not isinstance(name, str):
        raise malformed()
    return f"{kind}:{name}"


def read_node(unique_id, node):
    if not isinstance(node, dict) or not isinstance(unique_id, str):
        raise malformed()
    key = short_key(node)
    kind = node["resource_type"]
    materialized = (node.get("config") or {}).get("materialized") if isinstance(node.get("config"), dict) else None
    # a seed's depends_on holds macros only: no "nodes" key means no nodes
    depends = node["depends_on"].get("nodes", []) if isinstance(node.get("depends_on"), dict) else []
    if not isinstance(depends, list) or not all(isinstance(item, str) for item in depends):
        raise malformed()
    attached = None
    if kind == "test" and isinstance(node.get("test_metadata"), dict):
        target, column = node.get("attached_node"), node.get("column_name")
        if not isinstance(target, str) or not isinstance(column, str):
            raise malformed()
        attached = (target, column)
    code = node.get("compiled_code")
    unresolved = None
    if kind not in ("model", "test") or materialized == "ephemeral":
        unresolved = "unsupported_node"
    elif code is None and attached is None:
        unresolved = "not_compiled"
    return key, Node(key=key, unique_id=unique_id, kind=kind, name=node["name"],
                     relation=unquote(node.get("relation_name")) if kind in ("model", "seed", "snapshot") else None,
                     compiled_code=code if isinstance(code, str) else None, depends_on=tuple(depends),
                     attached=attached, unresolved=unresolved)


def read_sources(raw):
    sources, unique = {}, {}
    if not isinstance(raw, dict):
        raise malformed()
    for unique_id, source in raw.items():
        if not isinstance(source, dict) or not isinstance(source.get("source_name"), str) \
                or not isinstance(source.get("name"), str):
            raise malformed()
        key = f"{source['source_name']}.{source['name']}"
        sources[key] = unquote(source.get("relation_name"))
        unique[unique_id] = key
    return sources, unique


def order(nodes):
    """Nodes ordered so each follows the nodes it reads; a cycle is an error. Deterministic: ties by key."""
    done, state = {}, {}

    def visit(key):
        if state.get(key) == "done":
            return
        if state.get(key) == "open":
            raise AnalysisError(ROLE, "manifest_cycle")
        state[key] = "open"
        for dependency in nodes[key].depends_on:
            if dependency in nodes:
                visit(dependency)
        state[key] = "done"
        done[key] = nodes[key]

    for key in sorted(nodes):
        visit(key)
    return done


def load_manifest(path):
    """The Manifest of the file at path; AnalysisError (exit 3) naming the role and a code, never a value."""
    try:
        document, raw = parser.load(path, LIMITS)
    except parser.InputError as exc:
        raise AnalysisError(ROLE, exc.code) from None
    if not isinstance(document, dict):
        raise malformed()
    metadata = document.get("metadata")
    if not isinstance(metadata, dict) or metadata.get("dbt_schema_version") != SCHEMA_V12:
        raise AnalysisError(ROLE, "manifest_version_unsupported")
    raw_nodes = document.get("nodes")
    if not isinstance(raw_nodes, dict):
        raise malformed()
    sources, source_ids = read_sources(document.get("sources", {}))
    nodes, by_unique_id = {}, {}
    for unique_id in sorted(raw_nodes):
        key, node = read_node(unique_id, raw_nodes[unique_id])
        if key in nodes:
            raise malformed()
        nodes[key] = node
        by_unique_id[unique_id] = key
    translate = {**by_unique_id, **source_ids}
    resolved = {}
    for key, node in nodes.items():
        depends = tuple(sorted(translate[item] for item in node.depends_on if item in translate))
        attached = None
        if node.attached:
            target = translate.get(node.attached[0])
            if target is None:
                raise malformed()
            attached = (target, node.attached[1])
        resolved[key] = Node(**{**node.__dict__, "depends_on": depends, "attached": attached})
    index = {}
    for key, node in resolved.items():
        if node.relation:
            index.setdefault(node.relation, []).append(key)
    for key, relation in sources.items():
        if relation:
            index.setdefault(relation, []).append(key)
    info = {"dbt_version": metadata.get("dbt_version"), "schema": metadata["dbt_schema_version"]}
    return Manifest(nodes=order(resolved), sources=sources, index=index, compile_info=info,
                    sha256="sha256:" + hashlib.sha256(raw).hexdigest())
