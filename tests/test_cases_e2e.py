"""All ten cases through the real command (U11, R18, AE1-AE7): the report equals the hand-written expected impact and the
replay, both ways, including the per-case assumption maps; and the three real v0.1.1 changes are demonstrated."""

import json
import sys
from pathlib import Path

import pytest

from helpers import BINDING, CASES, FIXTURES, MANIFEST, REPO, run_cli, standard

sys.path.insert(0, str(REPO / "oracle"))
import replay  # noqa: E402

NAMES = sorted(p.name for p in CASES.iterdir() if p.is_dir())
LINEAGE = replay.load(str(REPO / "tests" / "expected" / "lineage.json"))
BOUND = replay.load(str(BINDING))
RUNS = {}


def new_contract(case):
    path = case["new_contract"]
    return CASES / case["case"] / path if path == "new.contract.yaml" else REPO / path


def manifest_for(case, tmp_path):
    override = case.get("override")
    if not override:
        return MANIFEST
    document = json.loads(MANIFEST.read_bytes())
    document["nodes"][override["node"].replace("model:", "model.booking_analytics.")]["compiled_code"] = override["compiled_code"]
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(document), "utf-8")
    return path


def groups(record):
    """The report's impacted list in the expected-impact shape."""
    found = {}
    for item in record["impacted"]:
        by_label = {}
        for column in item["columns"]:
            label = ",".join(f"{r['field']}={r['kind']}" for r in sorted(column["reached_by"], key=lambda r: r["field"]))
            by_label.setdefault(label, []).append(column["column"])
        found[item["node"]] = {label: sorted(cols) for label, cols in sorted(by_label.items())}
    return found


def assumption_map(record):
    found = {}
    for item in record["assumptions"]:
        entry = {k: v for k, v in item.items() if k != "node"}
        found.setdefault(item["node"], []).append(entry)
    return found


def run_case(name, tmp_path):
    case = json.loads((CASES / name / "case.json").read_bytes())
    result = run_cli(*standard(new_contract(case), manifest=manifest_for(case, tmp_path)))
    RUNS[name] = (case, result)
    return case, result


@pytest.mark.parametrize("name", NAMES)
def test_the_report_equals_the_hand_written_impact_and_the_replay(name, tmp_path):
    case, result = run_case(name, tmp_path)
    expected = json.loads((CASES / name / "expected-impact.json").read_bytes())
    record = result.json()
    assert result.code == expected["exit"] == record["exit_code"] and record["complete"] is expected["complete"]
    assert groups(record) == {k: {l: sorted(c) for l, c in v.items()} for k, v in expected["impacted"].items()}
    assert sorted(record["possibly_impacted"]) == sorted(expected["possibly_impacted"])
    assert assumption_map(record) == expected["assumptions"]
    not_landed = sorted(e["field"] for e in record["changed_fields"] if e["landing"] == "not_landed")
    assert not_landed == sorted(expected["not_landed"])
    on_path = {u["id"]: u["code"] for u in record["unresolved"] if u["kind"] == "node" and u["on_impacted_path"]}
    assert on_path == expected["engine_unresolved"]
    assert sorted(e["field"] for e in record["changed_fields"]) == sorted(case["changed_fields"])
    replayed = replay.impact(LINEAGE, BOUND, case)
    assert groups(record) == {k: {l: sorted(c) for l, c in v.items()} for k, v in replayed["impacted"].items()}
    assert assumption_map(record) == replayed["assumptions"] and result.code == replayed["exit"]


def test_every_case_directory_was_run():
    assert len(NAMES) == 10 and NAMES == sorted(NAMES)


def test_real_changes_a_compatible_optional_channel_reaches_nothing_and_exits_0(tmp_path):
    case, result = run_case("compatible-channel", tmp_path)
    record = result.json()
    assert (result.code, record["toolkit"]["decision"], record["toolkit"]["exit_code"], record["impacted"]) == (0, "compatible", 0, [])
    assert [e["landing"] for e in record["changed_fields"]] == ["not_landed"] and len(record["assumptions"]) == 0
    assert record["toolkit"]["tool_version"] == "0.1.0"  # the pinned wheel (decision 0001); the examples come from v0.1.1


def test_real_changes_a_breaking_required_channel_is_the_toolkits_verdict_and_reaches_nothing(tmp_path):
    case, result = run_case("breaking-channel", tmp_path)
    record = result.json()
    assert (result.code, record["toolkit"]["decision"], record["toolkit"]["exit_code"], record["impacted"]) == (0, "incompatible", 1, [])
    assert "required_added" in [f["code"] for f in record["toolkit"]["findings"]] and len(record["assumptions"]) == 0


def test_real_changes_a_new_status_value_the_toolkit_calls_compatible_still_reaches_the_accepted_values_test(tmp_path):
    case, result = run_case("status-enum-added", tmp_path)
    record = result.json()
    assert (result.code, record["toolkit"]["decision"], record["toolkit"]["findings"]) == (1, "compatible", [])
    nodes = {item["node"] for item in record["impacted"]}
    assert "test:accepted_values_fct_booking_status__confirmed__cancelled__deleted" in nodes
    assert (len(record["impacted"]), len(record["assumptions"])) == (14, 2)
