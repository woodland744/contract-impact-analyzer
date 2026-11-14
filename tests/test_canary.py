"""R15: a marker planted in every input field never appears in any output, on success and on error paths."""

import json

import pytest

from helpers import BASELINE, BINDING, CASES, INDICATORS, MANIFEST, METRICS, REPO, run_cli, standard

MARK = "canary-8d3f"


def planted_inputs(tmp_path):
    contract = (CASES / "status-enum-added" / "new.contract.yaml").read_text("utf-8")
    contract = contract.replace("deleted, pending]", f"deleted, pending, {MARK}-enum]")
    contract = contract.replace("title: Booking envelope, schema_version 1", f"title: {MARK}-title")
    contract = contract.replace("A full booking snapshot.", f"{MARK}-description.")
    contract = contract.replace("retention:\n  days: 7", f"retention:\n  days: 7\n# {MARK}-comment")
    new = tmp_path / "new.contract.yaml"
    new.write_text(contract, "utf-8")
    queries = tmp_path / "queries"
    queries.mkdir()
    for path in METRICS.glob("*.sql"):
        (queries / path.name).write_bytes(path.read_bytes())
    (queries / "marked.sql").write_text(f"select 1 as x -- {MARK}-query\n", "utf-8")
    (queries / "literal.sql").write_text(
        f"select m.bookings from published.mart_booking_daily as m where m.currency = '{MARK}-literal'", "utf-8")
    document = json.loads(MANIFEST.read_bytes())
    node = document["nodes"]["model.booking_analytics.fct_booking_event"]
    node["compiled_code"] = node["compiled_code"] + f"\n-- {MARK}-model"
    document["nodes"]["model.booking_analytics.fee_rejection"]["description"] = f"{MARK}-doc"
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(document), "utf-8")
    return new, queries, manifest


@pytest.mark.parametrize("fmt", ["json", "human"])
def test_no_marker_reaches_any_output_on_the_success_path(tmp_path, fmt):
    new, queries, manifest = planted_inputs(tmp_path)
    target = tmp_path / "report.out"
    for output in ([], ["--output", target]):
        result = run_cli(*standard(new, *output, manifest=manifest, queries=queries, fmt=fmt))
        assert result.code == 1
        seen = result.out + result.err + (target.read_text("utf-8") if output else "")
        assert MARK not in seen


@pytest.mark.parametrize("fmt", ["json", "human"])
def test_no_marker_reaches_any_output_on_the_error_paths(tmp_path, fmt):
    new, queries, manifest = planted_inputs(tmp_path)
    bad_values = {"binding_version": f"{MARK}-v", "contract": f"{MARK}-c", "source": f"{MARK}-s",
                  "compile_configuration": {"k": f"{MARK} x"}, "fields": {f"/{MARK}": ["x"]}}
    for key, value in bad_values.items():
        document = json.loads(BINDING.read_bytes())
        document[key] = value
        binding = tmp_path / f"binding-{key}.json"
        binding.write_text(json.dumps(document), "utf-8")
        result = run_cli(*standard(new, binding=binding, manifest=manifest, queries=queries, fmt=fmt))
        assert result.code == 3 and MARK not in result.out + result.err, key
    broken = tmp_path / "broken.json"
    broken.write_text('{"%s": 1, "%s": 2}' % (MARK, MARK), "utf-8")
    for kwargs in ({"manifest": broken}, {"binding": broken}):
        result = run_cli(*standard(new, **{"queries": queries, **kwargs}, fmt=fmt))
        assert result.code == 3 and MARK not in result.out + result.err
    bad_contract = tmp_path / "bad.contract.yaml"
    bad_contract.write_text(BASELINE.read_text("utf-8").replace("name: booking_event", f"name: {MARK}-name"), "utf-8")
    result = run_cli(*standard(bad_contract, queries=queries, fmt=fmt))
    assert result.code == 3 and MARK not in result.out + result.err
    result = run_cli(*standard(new, queries=tmp_path / MARK, fmt=fmt))
    assert result.code == 3 and MARK not in result.out + result.err


def test_a_marker_in_a_query_that_cannot_be_read_never_appears(tmp_path):
    new, queries, manifest = planted_inputs(tmp_path)
    (queries / "latin.sql").write_bytes(b"select '\xe9' as x -- " + MARK.encode())
    result = run_cli(*standard(new, manifest=manifest, queries=queries))
    record = result.json()
    assert MARK not in result.out and any(u["code"] == "not_utf8" for u in record["unresolved"])
