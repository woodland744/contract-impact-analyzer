"""The engine against the hand-written expectations (U7): per node its output columns, edges and row-level
dependencies equal tests/expected/lineage.json exactly, in both directions."""

import json
from pathlib import Path

import pytest

from contract_impact import lineage, queries
from contract_impact import manifest as reader

REPO = Path(__file__).resolve().parents[1]
EXPECTED = json.loads((REPO / "tests" / "expected" / "lineage.json").read_bytes())["nodes"]
MANIFEST = reader.load_manifest(str(REPO / "fixtures" / "streaming" / "manifest.json"))
RESULTS = lineage.analyze_manifest(MANIFEST)
LINEAGE_KEYS = sorted(k for k, n in EXPECTED.items() if "attached" not in n and not k.startswith("query:"))


@pytest.mark.parametrize("key", LINEAGE_KEYS)
def test_the_engine_equals_the_expected_lineage(key):
    result = RESULTS[key]
    assert result.unresolved is None, (key, result.unresolved)
    got = result.compact()
    want = EXPECTED[key]
    assert got["columns"] == want["columns"]
    assert {c: sorted(e) for c, e in got["edges"].items()} == {c: sorted(e) for c, e in want["edges"].items()}
    assert got["rows"] == sorted(want["rows"])


def test_every_model_and_singular_test_is_covered_and_nothing_else():
    assert sorted(RESULTS) == LINEAGE_KEYS


def test_the_full_engine_output_including_the_queries_equals_the_expectations_in_both_directions():
    found, ignored = queries.load_queries(str(REPO / "fixtures" / "streaming" / "sql" / "metrics"), MANIFEST,
                                          lineage.published_names(MANIFEST, RESULTS))
    everything = {**RESULTS, **found}
    expected_nodes = {key for key, node in EXPECTED.items() if "attached" not in node}
    assert set(everything) == expected_nodes and ignored == 0
    for key in expected_nodes:
        got, want = everything[key].compact(), EXPECTED[key]
        assert (got["columns"], got["rows"]) == (want["columns"], sorted(want["rows"])), key
        assert got["assumptions"] == want["assumptions"], key
        assert {c: sorted(e) for c, e in got["edges"].items()} == {c: sorted(e) for c, e in want["edges"].items()}, key
    attached = {k: n["attached"] for k, n in EXPECTED.items() if "attached" in n}
    assert len(attached) == 8
    for key, target in attached.items():
        model, column = target.split(".")
        assert column in everything[f"model:{model}"].columns, key


def test_the_assumptions_over_the_vendored_project_are_exactly_the_expected_eight():
    """Two-sided: the engine lists the same left joins as the hand-written expectation, which names them by reading the SQL
    (none of them has its right side in a row clause, so each carries the at-most-one-match assumption)."""
    found = {key: result.assumptions for key, result in RESULTS.items() if result.assumptions}
    expected = {key: node["assumptions"] for key, node in EXPECTED.items() if node.get("assumptions")}
    assert found == expected
    assert {key: [(e["right"], e["read"]) for e in entries] for key, entries in found.items()} == {
        "model:fct_booking": [("c", True), ("p", True)], "model:fct_booking_fee": [("b", True), ("p", True)],
        "model:fee_decision": [("k", True), ("p", True), ("run", True), ("rv", True)]}
    assert sum(len(entries) for entries in found.values()) == 8
