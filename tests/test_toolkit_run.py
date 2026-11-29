"""Running the hash-pinned toolkit and binding its result (U9, R2, KTD9)."""

import sys
from pathlib import Path

import pytest

from contract_impact import toolkit_run
from contract_impact.errors import AnalysisError

REPO = Path(__file__).resolve().parents[1]
CONTRACTS = REPO / "fixtures" / "contracts"
BASELINE = CONTRACTS / "booking-event.baseline.contract.yaml"
COMPATIBLE = CONTRACTS / "examples" / "compatible" / "booking-event.contract.yaml"
BREAKING = CONTRACTS / "examples" / "breaking" / "booking-event.contract.yaml"
INDICATORS = CONTRACTS / "quality-indicators.yaml"

STUB = '''
import json, sys, time
args = sys.argv[1:]
out = args[args.index("--output") + 1]
mode = {mode!r}
if mode == "sleep":
    time.sleep(30)
result = {{"result_version": 1, "operation": "compatibility", "decision": "compatible", "exit_code": 0, "findings": [],
          "tool_version": "0.1.0", "input_hashes": {{}}}}
exit_code = 0
if mode == "mismatch":
    result["exit_code"] = 1
if mode == "version2":
    result["result_version"] = 2
if mode == "exit-differs":
    exit_code = 1
if mode == "garbage":
    open(out, "w").write("{{not json")
else:
    open(out, "w").write(json.dumps(result))
sys.exit(exit_code)
'''


def stub(tmp_path, mode):
    path = tmp_path / f"stub_{mode}.py"
    path.write_text(STUB.format(mode=mode), "utf-8")
    return [sys.executable, "-I", str(path)]


def run(old, new, **kwargs):
    kwargs.setdefault("indicators", INDICATORS)
    return toolkit_run.run_toolkit(str(old), str(new), **kwargs)


def test_the_compatible_example_is_compatible_with_the_tool_version_and_the_hashes_of_the_copies(tmp_path):
    result = run(BASELINE, COMPATIBLE, workdir=str(tmp_path))
    assert (result.decision, result.exit_code, result.tool_version, result.findings) == ("compatible", 0, "0.1.0", [])
    assert result.hashes["old"] == "sha256:c9759fafcde674880d5b1fc410536becd0f2758f916cdf72a2d234e058d594a4"
    assert set(result.hashes) == {"old", "new", "indicators"}
    assert result.old["name"] == "booking_event" and "channel" in result.new["schema"]["properties"]


def test_the_breaking_example_is_incompatible_and_its_findings_are_path_and_code_only(tmp_path):
    result = run(BASELINE, BREAKING, workdir=str(tmp_path))
    assert (result.decision, result.exit_code) == ("incompatible", 1)
    assert ("/channel", "required_added") in result.findings
    assert all(isinstance(item, tuple) and len(item) == 2 for item in result.findings)


def test_a_review_decision_keeps_its_code(tmp_path):
    result = run(BASELINE, REPO / "tests" / "cases" / "property-id-pattern" / "new.contract.yaml", workdir=str(tmp_path))
    assert (result.decision, result.exit_code, result.findings) == ("review_required", 2, [("/property_id", "pattern_changed")])


def test_the_private_copy_directory_is_gone_after_success_and_after_every_error(tmp_path):
    base = tmp_path / "work"
    base.mkdir()
    (base / "bystander.txt").write_text("keep", "utf-8")
    run(BASELINE, COMPATIBLE, workdir=str(base))
    for mode in ("mismatch", "version2", "garbage", "exit-differs"):
        with pytest.raises(AnalysisError):
            run(BASELINE, COMPATIBLE, workdir=str(base), command=stub(tmp_path, mode))
    with pytest.raises(AnalysisError):
        run(BASELINE, tmp_path / "absent.yaml", workdir=str(base))
    assert sorted(p.name for p in base.iterdir()) == ["bystander.txt"]


@pytest.mark.parametrize(("mode", "code"), [("mismatch", "toolkit_result_mismatch"), ("version2", "toolkit_result_mismatch"),
                                            ("exit-differs", "toolkit_result_mismatch"), ("garbage", "toolkit_result_mismatch")])
def test_a_result_that_disagrees_with_the_process_or_the_format_is_refused(tmp_path, mode, code):
    with pytest.raises(AnalysisError) as caught:
        run(BASELINE, COMPATIBLE, workdir=str(tmp_path), command=stub(tmp_path, mode))
    assert (caught.value.role, caught.value.code) == ("toolkit", code)


def test_a_toolkit_that_outlives_the_timeout_is_toolkit_failed(tmp_path):
    with pytest.raises(AnalysisError) as caught:
        run(BASELINE, COMPATIBLE, workdir=str(tmp_path), command=stub(tmp_path, "sleep"), timeout=1)
    assert (caught.value.role, caught.value.code) == ("toolkit", "toolkit_failed")


def test_a_toolkit_that_cannot_start_is_toolkit_failed(tmp_path):
    with pytest.raises(AnalysisError) as caught:
        run(BASELINE, COMPATIBLE, workdir=str(tmp_path), command=[str(tmp_path / "no-such-program")])
    assert caught.value.code == "toolkit_failed"


def test_an_invalid_envelope_is_envelope_invalid_and_never_echoes_its_content(tmp_path):
    document = BASELINE.read_bytes().decode("utf-8").replace("name: booking_event", "name: canary-5c2e")
    bad = tmp_path / "bad.contract.yaml"
    bad.write_text(document, "utf-8")
    with pytest.raises(AnalysisError) as caught:
        run(bad, COMPATIBLE, workdir=str(tmp_path))
    assert (caught.value.role, caught.value.code) == ("contracts", "envelope_invalid")
    assert "canary-5c2e" not in str(caught.value)


def test_a_contract_that_lists_indicators_without_the_manifest_is_a_toolkit_error_not_an_invalid_envelope(tmp_path):
    with pytest.raises(AnalysisError) as caught:
        toolkit_run.run_toolkit(str(BASELINE), str(COMPATIBLE), workdir=str(tmp_path))
    assert (caught.value.role, caught.value.code) == ("toolkit", "toolkit_error")


def test_a_missing_or_unsupported_input_names_its_role_and_a_code(tmp_path):
    with pytest.raises(AnalysisError) as caught:
        run(tmp_path / "absent.yaml", COMPATIBLE, workdir=str(tmp_path))
    assert (caught.value.role, caught.value.code) == ("old", "not_found")
    odd = tmp_path / "x.txt"
    odd.write_text("a", "utf-8")
    with pytest.raises(AnalysisError) as caught:
        run(BASELINE, odd, workdir=str(tmp_path))
    assert (caught.value.role, caught.value.code) == ("new", "unsupported_extension")


def test_the_toolkit_gets_no_environment_beyond_what_it_needs(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_TOKEN", "canary-7a")
    probe = tmp_path / "probe.py"
    probe.write_text("import os, sys, json\nout = sys.argv[sys.argv.index('--output') + 1]\n"
                     "open(out, 'w').write(json.dumps({'result_version': 1, 'operation': 'compatibility', 'decision': 'compatible', "
                     "'exit_code': 0, 'findings': [{'path': '/x', 'code': 'env_' + '_'.join(sorted(k.lower() for k in os.environ))}], "
                     "'tool_version': '0.1.0'}))\n", "utf-8")
    result = run(BASELINE, COMPATIBLE, workdir=str(tmp_path), command=[sys.executable, "-I", str(probe)])
    assert result.findings == [("/x", "env_lang_path_tz")]


@pytest.mark.parametrize(("name", "content", "code"), [
    ("latin.contract.yaml", b"name: caf\xe9\n", "invalid_utf8"),
    ("dup.contract.yaml", b"name: a\nname: b\n", "duplicate_key"),
    ("deep.contract.json", b"[" * 5000 + b"]" * 5000, "too_deep"),
])
def test_a_contract_that_does_not_parse_names_its_role_and_the_loaders_code_before_the_toolkit_runs(tmp_path, name, content, code):
    bad = tmp_path / name
    bad.write_bytes(content)
    for role, args in (("old", (bad, COMPATIBLE)), ("new", (BASELINE, bad))):
        with pytest.raises(AnalysisError) as caught:
            run(*args, workdir=str(tmp_path), command=[sys.executable, "-I", "-c", "raise SystemExit(99)"])
        assert (caught.value.role, caught.value.code) == (role, code)
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("contract-impact-")]
