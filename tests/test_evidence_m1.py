"""docs/evidence/m1.md: every exit-check row's status is pinned (workspace rule: a checklist test pins each
row's exact status, with a control in each direction). A row that flips, appears or disappears fails here."""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOC = REPO / "docs" / "evidence" / "m1.md"
ROW = re.compile(r"^\| (\d+) \| .*? \| \*\*(passed|failed|pending)\*\*", re.MULTILINE)
EXPECTED = {n: "passed" for n in range(1, 15)}


def statuses(text):
    return {int(number): status for number, status in ROW.findall(text)}


def mismatches(text, expected):
    """(row, expected, found) for every row whose status differs, is missing or is not expected."""
    found = statuses(text)
    return sorted((n, expected.get(n), found.get(n)) for n in set(expected) | set(found)
                  if expected.get(n) != found.get(n))


def test_every_row_of_the_exit_check_table_has_its_pinned_status():
    assert mismatches(DOC.read_bytes().decode("utf-8"), EXPECTED) == []


def table(rows):
    return "".join(f"| {n} | check {n} | **{status}** (note) | file |\n" for n, status in rows.items())


EXPECTED_SAMPLE = {1: "passed", 2: "pending", 3: "failed"}


def test_a_row_that_flips_either_way_is_found():
    assert mismatches(table(EXPECTED_SAMPLE), EXPECTED_SAMPLE) == []
    assert mismatches(table({**EXPECTED_SAMPLE, 1: "failed"}), EXPECTED_SAMPLE) == [(1, "passed", "failed")]
    assert mismatches(table({**EXPECTED_SAMPLE, 2: "passed"}), EXPECTED_SAMPLE) == [(2, "pending", "passed")]


def test_a_missing_or_an_extra_row_is_found():
    without_third = {n: s for n, s in EXPECTED_SAMPLE.items() if n != 3}
    assert mismatches(table(without_third), EXPECTED_SAMPLE) == [(3, "failed", None)]
    assert mismatches(table({**EXPECTED_SAMPLE, 4: "passed"}), EXPECTED_SAMPLE) == [(4, None, "passed")]
