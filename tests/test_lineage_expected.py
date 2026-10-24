"""The engine against the hand-written expectations (U7): per node its output columns, edges and row-level
dependencies equal tests/expected/lineage.json exactly, in both directions."""

import json
from pathlib import Path

import pytest

from contract_impact import lineage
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
