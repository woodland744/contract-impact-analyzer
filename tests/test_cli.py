"""The command line (U10, R1, R14, R15, KTD16): exit codes that carry meaning, and no way for Python's own to escape."""

import json
import stat

import pytest

from contract_impact import cli as command
from helpers import BASELINE, BINDING, MANIFEST, standard

from contract_impact import report


def test_a_change_that_reaches_something_exits_1_with_a_valid_json_report(cli, case_path):
    result = cli(*standard(case_path("status-enum-added")))
    assert result.code == 1 and result.err == ""
    record = result.json()
    report.validate(record)
    assert (record["outcome"], record["complete"], record["toolkit"]["decision"]) == ("impact", True, "compatible")


def test_a_bound_field_nobody_reads_exits_0(cli, case_path):
    record = cli(*standard(case_path("emitted-at-pattern"))).json()
    assert (record["exit_code"], record["outcome"], record["impacted"]) == (0, "no_impact", [])
    assert record["toolkit"]["decision"] == "review_required" and record["toolkit"]["findings"] == [
        {"code": "pattern_changed", "path": "/emitted_at"}]


def test_a_breaking_change_the_toolkit_blocks_still_exits_0_when_nothing_downstream_is_reached(cli, case_path):
    result = cli(*standard(case_path("breaking-channel")))
    record = result.json()
    assert result.code == 0 and record["toolkit"]["decision"] == "incompatible"
    assert [f["code"] for f in record["toolkit"]["findings"] if f["code"] == "required_added"] == ["required_added"]
    assert record["changed_fields"][0]["landing"] == "not_landed"


def planted_star_manifest(tmp_path):
    document = json.loads(MANIFEST.read_bytes())
    document["nodes"]["model.booking_analytics.stg_ledger"]["compiled_code"] = 'select * from "booking"."ingest"."ledger"'
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(document), "utf-8")
    return path


def test_unresolved_lineage_on_the_path_exits_2_and_is_never_read_as_no_impact(cli, case_path, tmp_path):
    result = cli(*standard(case_path("star-from-source"), manifest=planted_star_manifest(tmp_path)))
    record = result.json()
    assert result.code == 2 and record["outcome"] == "incomplete" and record["complete"] is False and record["impacted"] == []
    assert "model:stg_ledger" in record["possibly_impacted"] and len(record["possibly_impacted"]) == 27


def test_an_old_field_with_no_binding_exits_2(cli, case_path, tmp_path):
    binding = json.loads(BINDING.read_bytes())
    del binding["fields"]["/status"]
    path = tmp_path / "binding.json"
    path.write_text(json.dumps(binding), "utf-8")
    result = cli(*standard(case_path("status-enum-added"), binding=path))
    assert result.code == 2 and {"code": "unbound_field", "id": "/status", "kind": "field", "on_impacted_path": True} in result.json()["unresolved"]


def test_a_structurally_invalid_binding_exits_3_even_when_the_change_reaches_something(cli, case_path, tmp_path):
    path = tmp_path / "binding.json"
    path.write_text(json.dumps({"binding_version": 1}), "utf-8")
    result = cli(*standard(case_path("status-enum-added"), binding=path))
    assert result.code == 3 and result.json()["error"] == {"code": "invalid_binding", "role": "binding"}


@pytest.mark.parametrize("args", [[], ["--nope"], ["only-one"], [str(BASELINE), str(BASELINE)],
                                  [str(BASELINE), str(BASELINE), "--manifest", str(MANIFEST), "--binding", str(BINDING), "--format", "xml"]])
def test_an_argument_error_exits_3_with_usage_error_and_never_2(cli, args):
    result = cli(*args)
    assert result.code == 3 and "usage_error" in result.out and result.err == ""


def test_help_and_version_exit_0(cli):
    assert cli("--help").code == 0 and cli("--version").code == 0


def test_a_forced_exception_exits_3_naming_the_type_only(monkeypatch, capsys):
    def boom(args):
        raise RuntimeError("canary-1f3a")

    monkeypatch.setattr(command, "analyze", boom)
    code = command.main(["a", "b", "--manifest", "m", "--binding", "b"])
    out = capsys.readouterr()
    assert code == 3 and "internal_error (RuntimeError)" in out.out and "canary" not in out.out + out.err


def test_neither_a_keyboard_interrupt_nor_a_system_exit_escapes_with_python_codes(monkeypatch, capsys):
    for exc in (KeyboardInterrupt(), SystemExit(1), SystemExit(2), SystemExit("text")):
        def boom(args, exc=exc):
            raise exc

        monkeypatch.setattr(command, "analyze", boom)
        assert command.main(["a", "b", "--manifest", "m", "--binding", "b"]) == 3
    capsys.readouterr()


def test_a_report_that_cannot_be_built_is_one_fixed_line_and_exit_3(monkeypatch, capsys):
    def broken(error, exception=None):
        raise ValueError("canary-2b")

    monkeypatch.setattr(command.reports, "build_error_report", broken)
    code = command.main(["--nope"])
    out = capsys.readouterr()
    assert code == 3 and out.out == "" and out.err == command.FALLBACK + "\n"


def test_the_report_is_written_atomically_and_replaces_an_existing_file(cli, case_path, tmp_path):
    target = tmp_path / "report.json"
    target.write_text("old", "utf-8")
    result = cli(*standard(case_path("status-enum-added"), "--output", target))
    assert result.code == 1 and result.out == ""
    assert json.loads(target.read_text("utf-8"))["outcome"] == "impact"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["report.json"]


def test_an_output_into_an_unwritable_directory_exits_3_and_leaves_nothing(cli, case_path, tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        result = cli(*standard(case_path("status-enum-added"), "--output", locked / "r.json"))
        assert result.code == 3 and "output_unwritable" in result.err
        assert list(locked.iterdir()) == []
    finally:
        locked.chmod(0o755)


def test_a_toolkit_error_exits_3(cli, case_path):
    args = [a for a in standard(case_path("status-enum-added"))]
    index = args.index("--indicators")
    del args[index:index + 2]
    result = cli(*args)
    assert result.code == 3 and result.json()["error"] == {"code": "toolkit_error", "role": "toolkit"}


def test_a_missing_manifest_names_its_role_and_the_rule(cli, case_path, tmp_path):
    result = cli(*standard(case_path("status-enum-added"), manifest=tmp_path / "absent.json"))
    assert result.code == 3 and result.json()["error"] == {"code": "not_found", "role": "manifest"}


def test_human_output_is_the_default_and_names_the_exit(cli, case_path):
    result = cli(*standard(case_path("status-enum-added"), fmt="human"))
    assert result.code == 1 and result.out.startswith("contract-impact 0.1.0: IMPACT (exit 1), complete")
    assert "Assumptions (2 left joins assumed" in result.out and "assumes at most one match" in result.out


def test_a_change_the_toolkit_does_not_call_compatible_is_warned_about_directly_after_the_headline(cli):
    from helpers import FIXTURES

    breaking = FIXTURES / "contracts" / "examples" / "breaking" / "booking-event.contract.yaml"
    result = cli(*standard(breaking, fmt="human"))
    lines = result.out.split("\n")
    assert result.code == 0 and lines[0] == "contract-impact 0.1.0: NO_IMPACT (exit 0), complete"
    assert lines[1] == ("WARNING: the toolkit says incompatible (exit 1); this exit code reports downstream reach only, "
                        "so gate compatibility separately.")
    assert cli(*standard(breaking)).json()["toolkit"]["compatible"] is False


def test_a_compatible_change_has_no_warning_and_says_so_in_the_json(cli, case_path):
    result = cli(*standard(case_path("status-enum-added"), fmt="human"))
    assert "WARNING" not in result.out
    assert cli(*standard(case_path("status-enum-added"))).json()["toolkit"]["compatible"] is True


def test_the_review_required_decision_is_warned_about_too(cli, case_path):
    result = cli(*standard(case_path("emitted-at-pattern"), fmt="human"))
    assert result.out.split("\n")[1].startswith("WARNING: the toolkit says review_required (exit 2); ")
