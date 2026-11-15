"""docs/release-checklist.md: every R1-R19 and AE1-AE7 has exactly one row, every cited test exists, and every row's
status is pinned (a control in each direction)."""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOC = REPO / "docs" / "release-checklist.md"
ROW = re.compile(r"^\| ((?:R|AE)\d+) \| .*? \| (.*?) \| (.*?) \| \*\*(passed|failed|pending)\*\* \|$", re.MULTILINE)
CITE = re.compile(r"`(tests/[A-Za-z0-9_/.]+?)(?:::([a-z0-9_]+))?`")
EXPECTED = {**{f"R{n}": "passed" for n in range(1, 20)}, **{f"AE{n}": "passed" for n in range(1, 8)}}


def rows(text):
    return [(i, proof, status) for i, proof, _, status in ROW.findall(text)]


def mismatches(text, expected):
    """(id, expected, found) for each row that differs, is missing, is extra or is repeated."""
    found = rows(text)
    ids = [i for i, _, _ in found]
    status = {i: s for i, _, s in found}
    bad = [(i, expected.get(i), status.get(i)) for i in set(expected) | set(status) if expected.get(i) != status.get(i)]
    bad += [(i, "once", "repeated") for i in set(ids) if ids.count(i) > 1]
    return sorted(bad, key=str)


def missing_citations(text):
    """Cited test files or tests that do not exist."""
    bad = []
    for _, proof, _ in rows(text):
        for path, name in CITE.findall(proof):
            target = REPO / path
            if not target.is_file() or (name and f"def {name}(" not in target.read_text("utf-8")):
                bad.append(path + (f"::{name}" if name else ""))
    return sorted(set(bad))


def test_every_requirement_and_example_has_its_pinned_status():
    assert mismatches(DOC.read_text("utf-8"), EXPECTED) == []


def test_every_cited_test_file_and_test_exists_and_every_row_cites_one():
    text = DOC.read_text("utf-8")
    assert missing_citations(text) == []
    assert all(CITE.search(proof) or "docs/" in proof for _, proof, _ in rows(text))


def table(items):
    return "".join(f"| {i} | what | `tests/test_cli.py` | m3.md | **{s}** |\n" for i, s in items.items())


SAMPLE = {"R1": "passed", "R2": "pending", "AE1": "failed"}


def test_the_pin_catches_a_flip_either_way_a_missing_an_extra_and_a_repeated_row():
    assert mismatches(table(SAMPLE), SAMPLE) == []
    assert mismatches(table({**SAMPLE, "R1": "failed"}), SAMPLE) == [("R1", "passed", "failed")]
    assert mismatches(table({**SAMPLE, "R2": "passed"}), SAMPLE) == [("R2", "pending", "passed")]
    assert mismatches(table({"R1": "passed", "R2": "pending"}), SAMPLE) == [("AE1", "failed", None)]
    assert mismatches(table({**SAMPLE, "R3": "passed"}), SAMPLE) == [("R3", None, "passed")]
    assert mismatches(table(SAMPLE) + table({"R1": "passed"}), SAMPLE) == [("R1", "once", "repeated")]


def test_a_citation_of_a_missing_file_or_test_is_found():
    row = "| R1 | what | `tests/test_cli.py::test_nope` and `tests/test_absent.py` | m3.md | **passed** |\n"
    assert missing_citations(row) == ["tests/test_absent.py", "tests/test_cli.py::test_nope"]
