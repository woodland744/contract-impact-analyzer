"""The binding file (U9, R5, KTD11): explicit, checked for completeness against the contracts and the manifest."""

import copy
import json
from pathlib import Path

import pytest
from data_contracts import parser

from contract_impact import binding as bindings
from contract_impact import manifest as reader
from contract_impact.errors import AnalysisError

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "fixtures"
BINDING = json.loads((FIXTURES / "streaming" / "binding.json").read_bytes())
OLD = parser.load(str(FIXTURES / "contracts" / "booking-event.baseline.contract.yaml"))[0]
NEW = parser.load(str(FIXTURES / "contracts" / "examples" / "compatible" / "booking-event.contract.yaml"))[0]
MANIFEST = reader.load_manifest(str(FIXTURES / "streaming" / "manifest.json"))


def write(tmp_path, document):
    path = tmp_path / "binding.json"
    path.write_text(json.dumps(document), "utf-8")
    return str(path)


def changed(mutate):
    document = copy.deepcopy(BINDING)
    mutate(document)
    return document


def load(tmp_path, document, old=OLD, new=NEW):
    return bindings.load_binding(write(tmp_path, document), old, new, MANIFEST)


def test_the_streaming_binding_loads_with_every_field_bound_and_its_source_known(tmp_path):
    result = load(tmp_path, BINDING)
    assert result.source == "ingest.ledger" and result.source_known and result.unbound == []
    assert result.columns["/status"] == ["status"] and len(result.columns) == 13
    assert result.configuration == {"build_mode": "full", "run_id": "impact_fixture"}


def test_a_field_only_in_the_new_contract_needs_no_binding(tmp_path):
    assert "/channel" not in load(tmp_path, BINDING).columns


def test_an_old_field_with_no_binding_is_unbound(tmp_path):
    result = load(tmp_path, changed(lambda d: d["fields"].pop("/status")))
    assert result.unbound == ["/status"]


def test_a_field_declared_not_landed_is_bound_to_nothing(tmp_path):
    result = load(tmp_path, changed(lambda d: d["fields"].update({"/status": "not_landed"})))
    assert result.columns["/status"] is None and result.unbound == []


def test_a_binding_to_a_source_the_manifest_lacks_is_flagged(tmp_path):
    result = load(tmp_path, changed(lambda d: d.update(source={"source_name": "ingest", "table": "nope"})))
    assert result.source == "ingest.nope" and result.source_known is False


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(extra=1),
    lambda d: d.update(binding_version=2),
    lambda d: d.update(binding_version=True),
    lambda d: d.update(contract="other"),
    lambda d: d["fields"].update({"/nowhere": ["x"]}),
    lambda d: d["fields"].update({"/status": ["bad name"]}),
    lambda d: d["fields"].update({"/status": [True]}),
    lambda d: d["fields"].update({"/status": []}),
    lambda d: d["fields"].update({"/status": "landed"}),
    lambda d: d["fields"].update({"status": ["status"]}),
    lambda d: d["source"].update(extra="x"),
    lambda d: d["source"].update(table="bad table"),
    lambda d: d["compile_configuration"].update({"build_mode": "full mode!"}),
    lambda d: d["compile_configuration"].update({"x": 1}),
    lambda d: d.pop("fields"),
])
def test_a_structural_problem_is_invalid_binding_naming_the_role_not_the_value(tmp_path, mutate):
    with pytest.raises(AnalysisError) as caught:
        load(tmp_path, changed(lambda d: (d["fields"].update({"/canary-3b9": ["x"]}), mutate(d))) if False else changed(mutate))
    assert (caught.value.role, caught.value.code) == ("binding", "invalid_binding")


def test_a_malformed_name_is_never_echoed(tmp_path):
    with pytest.raises(AnalysisError) as caught:
        load(tmp_path, changed(lambda d: d["fields"].update({"/status": ["canary-9d1 x"]})))
    assert "canary" not in str(caught.value)


def test_a_binding_that_is_not_json_or_has_a_duplicate_key_is_an_input_error_with_the_loaders_code(tmp_path):
    path = tmp_path / "b.json"
    path.write_text('{"a": 1, "a": 2}', "utf-8")
    with pytest.raises(AnalysisError) as caught:
        bindings.load_binding(str(path), OLD, NEW, MANIFEST)
    assert (caught.value.role, caught.value.code) == ("binding", "duplicate_key")
