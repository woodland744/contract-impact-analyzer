"""The report record (U10, R12, R13, R15, KTD15): schema, determinism, escaping and the atomic write."""

import copy
import json

import pytest

from contract_impact import report
from contract_impact.errors import AnalysisError
from helpers import run_cli, standard


@pytest.fixture(scope="module")
def sample():
    from helpers import CASES

    result = run_cli(*standard(CASES / "status-enum-added" / "new.contract.yaml"))
    return result.json()


def test_a_real_report_validates_and_its_json_is_sorted_ascii_with_a_final_newline(sample):
    report.validate(sample)
    text = report.render_json(sample)
    text.encode("ascii")
    assert text.endswith("}\n") and not text.endswith("\n\n") and json.loads(text) == sample
    assert text == json.dumps(sample, sort_keys=True, ensure_ascii=True, indent=2) + "\n"


def test_the_record_has_no_time_and_no_absolute_path(sample):
    text = report.render_json(sample)
    for banned in ("/workspace", "/tmp", "/media", "generated_at", "T0"):
        assert banned not in text


def test_the_record_lists_the_nodes_and_columns_in_a_fixed_order(sample):
    nodes = [item["node"] for item in sample["impacted"]]
    assert nodes == sorted(nodes)
    for item in sample["impacted"]:
        columns = [c["column"] for c in item["columns"]]
        assert columns == sorted(columns)


def test_the_assumptions_section_and_the_standing_notices_are_always_present(sample):
    assert [a["right"] for a in sample["assumptions"]] == ["c", "p"] and len(sample["notices"]) == 3
    assert any("at most one" in notice for notice in sample["notices"])


def test_the_schema_refuses_an_extra_key_a_wrong_type_and_a_wrong_exit_code(sample):
    for mutate in (lambda r: r.update(extra=1), lambda r: r.update(exit_code=3), lambda r: r.update(impact_version=2),
                   lambda r: r["impacted"][0].update(kind="other"), lambda r: r["toolkit"].pop("compatible"), lambda r: r["input_hashes"].update(old="md5:1"),
                   lambda r: r.pop("assumptions")):
        broken = copy.deepcopy(sample)
        mutate(broken)
        with pytest.raises(AnalysisError):
            report.validate(broken)


def test_an_error_report_validates_and_names_a_role_and_a_code_only():
    record = report.build_error_report(AnalysisError("binding", "invalid_binding"))
    assert record["error"] == {"role": "binding", "code": "invalid_binding"} and record["exit_code"] == 3
    assert report.render_human(record) == "contract-impact 0.1.0: ERROR (exit 3): binding: invalid_binding\n"


def test_human_text_escapes_line_separators_and_c1_controls_in_every_interpolated_value(sample):
    dirty = copy.deepcopy(sample)
    nasty = "a" + chr(0x2028) + "b" + chr(0x85) + "c" + chr(0x1B) + "[31m" + chr(0xFEFF)
    dirty["changed_fields"][0]["field"] = "/" + nasty
    dirty["unresolved"] = [{"kind": "node", "id": "model:" + nasty, "code": "parse_error", "on_impacted_path": True}]
    text = report.render_human(dirty)
    for char in (chr(0x2028), chr(0x85), chr(0x1B), chr(0xFEFF)):
        assert char not in text
    assert "\\u2028" in text and "\\u0085" in text and "\\u001b" in text and "\\ufeff" in text
    assert all(len(line) == len(line.strip("\r")) for line in text.split("\n"))


def test_the_escape_keeps_plain_text_and_spaces():
    assert report.escape("a b/c.d") == "a b/c.d" and report.escape("\t") == "\\u0009" and report.escape(chr(0x1F600)) == chr(0x1F600)


def test_a_write_is_atomic_and_a_failed_one_leaves_no_partial_file(tmp_path):
    target = tmp_path / "out.txt"
    report.write_atomic(str(target), "one\n")
    report.write_atomic(str(target), "two\n")
    assert target.read_text("utf-8") == "two\n" and [p.name for p in tmp_path.iterdir()] == ["out.txt"]
    with pytest.raises(AnalysisError) as caught:
        report.write_atomic(str(tmp_path / "missing" / "x.txt"), "a")
    assert caught.value.code == "output_unwritable" and [p.name for p in tmp_path.iterdir()] == ["out.txt"]
