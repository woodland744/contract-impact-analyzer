"""The replay oracle (U5, R17): it reproduces every hand-written expected impact, imports nothing but the standard
library, and fails when an error is planted in either the lineage or the expectation."""

import ast
import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("replay", REPO / "oracle" / "replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)

BINDING = REPO / "fixtures" / "streaming" / "binding.json"
EXPECTED = REPO / "tests" / "expected"
CASES = REPO / "tests" / "cases"


def planted(tmp_path, change_lineage=None, change_expected=None, case="status-enum-added"):
    """A copy of the lineage and the cases with one planted error; returns the replay's problems."""
    expected = tmp_path / "expected"
    expected.mkdir()
    lineage = json.loads((EXPECTED / "lineage.json").read_bytes())
    if change_lineage:
        change_lineage(lineage["nodes"])
    (expected / "lineage.json").write_text(json.dumps(lineage), "utf-8")
    cases = tmp_path / "cases"
    shutil.copytree(CASES, cases)
    if change_expected:
        path = cases / case / "expected-impact.json"
        data = json.loads(path.read_bytes())
        change_expected(data)
        path.write_text(json.dumps(data), "utf-8")
    return replay.run(str(BINDING), str(expected), str(cases))[0]


def test_the_replay_reproduces_every_expected_impact():
    problems, count = replay.run(str(BINDING), str(EXPECTED), str(CASES))
    assert (problems, count) == ([], 10)


def test_the_replay_imports_only_the_standard_library():
    tree = ast.parse((REPO / "oracle" / "replay.py").read_bytes())
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imported and imported <= set(sys.stdlib_module_names)


def test_dropping_one_row_level_dependency_fails_status_enum_added(tmp_path):
    problems = planted(tmp_path, lambda nodes: nodes["model:mart_booking_daily"]["rows"].remove("fct_booking.status"))
    assert any(p.startswith("status-enum-added: model:mart_booking_daily differs") for p in problems), problems


def test_an_error_planted_in_the_expectation_fails_too(tmp_path):
    def change(data):
        data["impacted"]["model:fct_booking"]["/status=direct"] = ["status", "amount_minor"]

    problems = planted(tmp_path, change_expected=change)
    assert problems == ["status-enum-added: model:fct_booking differs"]


def test_a_missing_and_an_extra_node_are_both_reported(tmp_path):
    def change(data):
        del data["impacted"]["query:bookings.sql"]
        data["impacted"]["query:net_fee_revenue.sql"] = {"/status=indirect": ["net_fee_revenue_minor"]}

    problems = planted(tmp_path, change_expected=change)
    assert sorted(problems) == ["status-enum-added: query:bookings.sql is reached but not expected",
                                "status-enum-added: query:net_fee_revenue.sql is expected but not reached"]


def test_a_wrong_exit_or_completeness_is_reported(tmp_path):
    problems = planted(tmp_path, change_expected=lambda data: data.update(exit=0, complete=False))
    assert sorted(problems) == ["status-enum-added: complete differs", "status-enum-added: exit differs"]


def test_a_planted_unresolved_node_makes_the_result_incomplete_and_everything_downstream_possibly_impacted():
    lineage = json.loads((EXPECTED / "lineage.json").read_bytes())
    binding = json.loads(BINDING.read_bytes())
    case = json.loads((CASES / "star-from-source" / "case.json").read_bytes())
    result = replay.impact(lineage, binding, case)
    assert (result["complete"], result["exit"], result["impacted"]) == (False, 2, {})
    assert "model:stg_ledger" in result["possibly_impacted"] and "model:stg_dimension_revision" not in result["possibly_impacted"]
    # the same case without the override reaches columns and is complete
    plain = dict(case, override=None)
    assert replay.impact(lineage, binding, plain)["exit"] == 1


def test_a_field_with_no_binding_is_not_landed_and_a_bound_field_nobody_reads_reaches_nothing():
    lineage = json.loads((EXPECTED / "lineage.json").read_bytes())
    binding = json.loads(BINDING.read_bytes())
    result = replay.impact(lineage, binding, {"changed_fields": ["/channel", "/emitted_at"], "override": None})
    assert (result["not_landed"], result["impacted"], result["exit"]) == (["/channel"], {}, 0)


def test_a_duplicate_key_in_an_input_is_refused(tmp_path):
    path = tmp_path / "dup.json"
    path.write_text('{"a": 1, "a": 2}', "utf-8")
    with pytest.raises(ValueError):
        replay.load(str(path))


def test_a_cycle_in_depends_on_is_refused():
    nodes = {"model:a": {"depends_on": ["b"]}, "model:b": {"depends_on": ["a"]}}
    with pytest.raises(ValueError):
        replay.topological(nodes)


def test_the_replay_reports_the_assumptions_of_the_impacted_nodes_only():
    lineage = json.loads((EXPECTED / "lineage.json").read_bytes())
    entry = {"right": "u", "read": True, "relations": ["u"], "left_keys": ["t.k"], "right_keys": ["u.k"]}
    lineage["nodes"]["model:fct_booking"]["assumptions"] = [entry]
    lineage["nodes"]["model:fct_booking_fee"]["assumptions"] = [dict(entry, right="w")]
    binding = json.loads(BINDING.read_bytes())
    case = json.loads((CASES / "status-enum-added" / "case.json").read_bytes())
    result = replay.impact(lineage, binding, case)
    assert result["assumptions"] == {"model:fct_booking": [entry]}   # fct_booking_fee is not reached by /status


def test_a_missing_or_an_extra_assumption_is_reported(tmp_path):
    problems = planted(tmp_path, change_expected=lambda data: data.update(assumptions={"model:fct_booking": [{"right": "x"}]}))
    assert problems == ["status-enum-added: assumptions differ"]
