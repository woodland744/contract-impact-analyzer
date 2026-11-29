"""docs/report-format.md's code table equals the codes the source can raise or report (plan U10)."""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOC = (REPO / "docs" / "report-format.md").read_text("utf-8")
SOURCE = {p: p.read_text("utf-8") for p in (REPO / "src" / "contract_impact").glob("*.py")}
RAISED = re.compile(r'AnalysisError\([^,()]+,\s*"([a-z_]+)"')
# The engine's reason codes are read from its constants; the others are produced as plain strings by the query reader and
# the closure.
ENGINE_CODES = set(re.findall(r'^[A-Z_]+ = "([a-z_]+)"$', SOURCE[REPO / "src" / "contract_impact" / "lineage.py"], re.MULTILINE))
UNRESOLVED = ENGINE_CODES | {"symlink", "not_utf8", "too_large", "unreadable", "unbound_field", "unknown_source", "field_name_unsupported"}
TABLE = re.compile(r"^\| `([a-z0-9_]+)` \|", re.MULTILINE)


def documented(text):
    """The codes of the table under the "Codes" heading."""
    return set(TABLE.findall(text.split("\n## Codes\n", 1)[1]))


def raised():
    return {code for text in SOURCE.values() for code in RAISED.findall(text)}


def test_every_raised_or_reported_code_is_documented_and_every_documented_code_is_real():
    codes = raised() | UNRESOLVED
    assert codes - documented(DOC) == set()
    assert documented(DOC) - codes == set()


def test_the_engine_codes_are_the_eight_it_defines():
    assert ENGINE_CODES == {"parse_error", "not_a_query", "unknown_relation", "unexpandable_star", "ambiguous_column",
                            "unknown_column", "unsupported_construct", "upstream_columns_unknown"}


def test_each_unresolved_code_occurs_in_the_source():
    text = "\n".join(SOURCE.values())
    assert [c for c in sorted(UNRESOLVED) if f'"{c}"' not in text] == []


def test_the_check_finds_a_missing_and_an_extra_code():
    assert documented(DOC.replace("| `usage_error` |", "| `other_code` |")) ^ documented(DOC) == {"usage_error", "other_code"}
