"""The shape of the hand-written expectations (U4): lineage.json covers every manifest model, test and query exactly
once, agrees with the manifest's dependency graph, and refers only to columns that exist; each case's contract differs
from the baseline only where case.json says, and each expected impact is well-formed. Nothing here runs the analyzer."""

import json
import re
from pathlib import Path

import pytest
from data_contracts import parser

REPO = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((REPO / "fixtures" / "streaming" / "manifest.json").read_bytes())
LINEAGE = json.loads((REPO / "tests" / "expected" / "lineage.json").read_bytes())["nodes"]
BINDING = json.loads((REPO / "fixtures" / "streaming" / "binding.json").read_bytes())
BASELINE = REPO / "fixtures" / "contracts" / "booking-event.baseline.contract.yaml"
QUERIES = sorted(p.name for p in (REPO / "fixtures" / "streaming" / "sql" / "metrics").glob("*.sql"))
CASES_DIR = REPO / "tests" / "cases"
CASES = sorted(p.name for p in CASES_DIR.iterdir() if p.is_dir())
TEN_CASES = ["amount-minor-money-unit", "booking-id-pattern", "breaking-channel", "compatible-channel",
             "currency-enum-removed", "emitted-at-pattern", "property-id-pattern", "star-from-source",
             "status-enum-added", "status-rule-extension"]
KINDS = {"direct", "indirect"}


def short_id(unique_id):
    """model.pkg.x -> model:x; test.pkg.x[.hash] -> test:x; source.pkg.a.b -> a.b (a relation name)."""
    kind, _, rest = unique_id.partition(".")
    parts = rest.split(".")[1:]
    if kind == "source":
        return ".".join(parts)
    name = parts[0]
    return f"{kind}:{name}"


def relation(short):
    return short.split(":", 1)[1] if ":" in short else short


def manifest_nodes():
    return {short_id(uid): sorted(relation(short_id(d)) for d in node["depends_on"]["nodes"])
            for uid, node in MANIFEST["nodes"].items()}


def split_ref(ref):
    return ref.lstrip("~").rsplit(".", 1)


def test_every_manifest_model_test_and_query_appears_exactly_once_and_nothing_else():
    expected = set(manifest_nodes()) | {f"query:{name}" for name in QUERIES}
    assert len(expected) == 19 + 13 + 7
    assert set(LINEAGE) == expected


def test_depends_on_equals_the_manifest_graph_for_models_and_tests():
    for key, deps in manifest_nodes().items():
        assert sorted(LINEAGE[key]["depends_on"]) == deps, key


def test_every_node_is_either_a_lineage_node_or_an_attached_generic_test():
    for key, node in LINEAGE.items():
        if "attached" in node:
            assert key.startswith("test:") and set(node) == {"depends_on", "attached"}, key
        else:
            assert set(node) == {"depends_on", "columns", "edges", "rows", "assumptions"}, key
            assert set(node["edges"]) == set(node["columns"]) and len(set(node["columns"])) == len(node["columns"]), key


def test_generic_tests_are_the_eight_attached_ones_with_their_manifest_column():
    generic = {short_id(uid): n for uid, n in MANIFEST["nodes"].items() if n["resource_type"] == "test" and n.get("test_metadata")}
    attached = {key for key, node in LINEAGE.items() if "attached" in node}
    assert attached == set(generic) and len(attached) == 8
    for key, node in generic.items():
        model = relation(short_id(node["attached_node"]))
        assert LINEAGE[key]["attached"] == f"{model}.{node['column_name']}", key


def model_columns():
    return {relation(key): node["columns"] for key, node in LINEAGE.items() if key.startswith("model:")}


def test_every_reference_names_a_column_of_a_relation_the_node_depends_on():
    columns = model_columns()
    for key, node in LINEAGE.items():
        refs = [node["attached"]] if "attached" in node else [r for edge in node["edges"].values() for r in edge] + node["rows"]
        for ref in refs:
            rel, column = split_ref(ref)
            assert rel in node["depends_on"], (key, ref)
            if rel in columns:
                assert column in columns[rel] or column == "#rows", (key, ref)
        for edge in (node.get("edges") or {}).values():
            bare = [r.lstrip("~") for r in edge]
            assert len(bare) == len(set(bare)), (key, "a reference appears once per column, with its best kind")
            assert all(not r.endswith(".#rows") or r.startswith("~") for r in edge), (key, "#rows is never a direct edge")
        assert all(not r.startswith("~") for r in node.get("rows", [])), key


def test_source_references_use_only_the_eight_manifest_sources():
    sources = {short_id(uid) for uid in MANIFEST["sources"]}
    assert len(sources) == 8
    for key, node in LINEAGE.items():
        for rel in node["depends_on"]:
            if "." in rel:
                assert rel in sources, (key, rel)


def test_the_ledger_columns_referenced_exist_in_the_vendored_ddl():
    ddl = (REPO / "fixtures" / "streaming" / "ddl" / "0002_ingest.sql").read_bytes().decode("utf-8")
    body = ddl[ddl.index("CREATE TABLE ingest.ledger ("):].split("\n);", 1)[0]
    columns = {m.group(1) for m in re.finditer(r"^  ([a-z_]+)\s", body, re.MULTILINE)}
    for node in LINEAGE.values():
        refs = [r for edge in (node.get("edges") or {}).values() for r in edge] + node.get("rows", [])
        for ref in refs:
            rel, column = split_ref(ref)
            if rel == "ingest.ledger":
                assert column in columns, ref


def test_kinds_mean_what_the_readme_says_and_pass_through_columns_are_direct():
    for column, refs in LINEAGE["model:fct_booking_event"]["edges"].items():
        assert refs == [f"stg_ledger.{column}"]


def flat_diff(old, new, pointer=""):
    """Pointers where two loaded documents differ: a dict is compared key by key, anything else as a value."""
    if isinstance(old, dict) and isinstance(new, dict):
        found = []
        for key in sorted(set(old) | set(new)):
            escaped = key.replace("~", "~0").replace("/", "~1")
            if key not in old or key not in new:
                found.append(f"{pointer}/{escaped}")
            else:
                found += flat_diff(old[key], new[key], f"{pointer}/{escaped}")
        return found
    return [] if (type(old) is type(new) and old == new) else [pointer]


def case_json(name):
    return json.loads((CASES_DIR / name / "case.json").read_bytes())


def test_the_ten_cases_exist_and_nothing_else():
    assert CASES == TEN_CASES


@pytest.mark.parametrize("name", TEN_CASES)
def test_the_case_contract_differs_from_the_baseline_only_where_the_case_declares(name):
    case = case_json(name)
    path = CASES_DIR / name / case["new_contract"] if case["new_contract"] == "new.contract.yaml" else REPO / case["new_contract"]
    old, _ = parser.load(str(BASELINE))
    new, _ = parser.load(str(path))
    assert sorted(flat_diff(old, new)) == sorted(case["edits"])


def test_every_acceptance_example_with_a_case_is_covered_by_one():
    covered = {ae for name in TEN_CASES for ae in case_json(name)["covers"]}
    assert {"AE1", "AE2", "AE3", "AE4", "AE5", "AE6", "AE7"} <= covered


@pytest.mark.parametrize("name", TEN_CASES)
def test_the_changed_fields_are_fields_of_a_contract_and_the_whole_record_case_lists_every_field(name):
    case = case_json(name)
    old, _ = parser.load(str(BASELINE))
    fields = {f"/{k}" for k in old["schema"]["properties"]} | {"/channel"}
    assert set(case["changed_fields"]) <= fields and case["changed_fields"] == sorted(case["changed_fields"])
    if case["whole_record"]:
        assert set(case["changed_fields"]) == set(BINDING["fields"])


def lineage_columns(key):
    node = LINEAGE[key]
    return [node["attached"].split(".", 1)[1]] if "attached" in node else node["columns"]


@pytest.mark.parametrize("name", TEN_CASES)
def test_the_expected_impact_is_well_formed(name):
    case = case_json(name)
    expected = json.loads((CASES_DIR / name / "expected-impact.json").read_bytes())
    assert expected["expected_version"] == 1 and expected["exit"] in (0, 1, 2)
    assert set(expected["assumptions"]) <= set(expected["impacted"])
    assert expected["complete"] is (expected["exit"] != 2)
    assert (expected["exit"] == 1) == bool(expected["impacted"])
    for key, groups in expected["impacted"].items():
        seen = []
        for group, columns in groups.items():
            pairs = [item.split("=") for item in group.split(",")]
            assert [f for f, _ in pairs] == sorted(f for f, _ in pairs), (name, key, group)
            assert {f for f, _ in pairs} <= set(case["changed_fields"]) and {k for _, k in pairs} <= KINDS, (name, key)
            seen += columns
        assert sorted(seen) == sorted(set(seen)) and set(seen) <= set(lineage_columns(key)), (name, key)
    for key in list(expected["possibly_impacted"]) + list(expected["engine_unresolved"]):
        assert key in LINEAGE, key
    assert expected["not_landed"] == sorted(f for f in case["changed_fields"] if f not in BINDING["fields"])


def test_only_the_star_case_has_possibly_impacted_nodes_and_an_override():
    for name in TEN_CASES:
        case = case_json(name)
        expected = json.loads((CASES_DIR / name / "expected-impact.json").read_bytes())
        assert bool(case["override"]) == bool(expected["possibly_impacted"]) == (name == "star-from-source")
