"""Changed fields (U9, R3, R4, KTD10): a typed comparison of each top-level field plus the fields the toolkit's findings name."""

from decimal import Decimal
from pathlib import Path

import pytest
from data_contracts import parser

from contract_impact import changes

REPO = Path(__file__).resolve().parents[1]
BASELINE = REPO / "fixtures" / "contracts" / "booking-event.baseline.contract.yaml"
CASES = REPO / "tests" / "cases"
EXAMPLES = REPO / "fixtures" / "contracts" / "examples"


def load(path):
    return parser.load(str(path))[0]


OLD = load(BASELINE)


def edit(mutate):
    import copy

    doc = copy.deepcopy(OLD)
    mutate(doc)
    return doc


def fields(old, new, findings=()):
    return changes.changed_fields(old, new, list(findings))


def test_the_compatible_example_changes_channel_by_definition_and_requiredness_is_untouched():
    result = fields(OLD, load(EXAMPLES / "compatible" / "booking-event.contract.yaml"))
    assert result.fields == {"/channel": ["definition"]} and not result.whole_record


def test_the_breaking_example_changes_channel_by_definition_requiredness_and_the_toolkit_code():
    result = fields(OLD, load(EXAMPLES / "breaking" / "booking-event.contract.yaml"), [("/channel", "required_added")])
    assert result.fields == {"/channel": ["definition", "required", "required_added"]}


def test_a_money_unit_change_is_a_field_of_the_semantics_finding_only():
    new = load(CASES / "amount-minor-money-unit" / "new.contract.yaml")
    result = fields(OLD, new, [("/semantics/money/~1amount_minor", "semantics_changed")])
    assert result.fields == {"/amount_minor": ["semantics_changed"]}


def test_a_compatible_enum_widening_is_found_by_the_comparison_although_the_toolkit_names_nothing():
    result = fields(OLD, load(CASES / "status-enum-added" / "new.contract.yaml"))
    assert result.fields == {"/status": ["definition"]}


def test_a_changed_pattern_is_a_definition_change_of_that_field_only():
    result = fields(OLD, load(CASES / "property-id-pattern" / "new.contract.yaml"), [("/property_id", "pattern_changed")])
    assert result.fields == {"/property_id": ["definition", "pattern_changed"]}


def test_numbers_are_compared_by_their_written_type_10_is_not_10_point_0():
    def bump(doc):
        doc["schema"]["properties"]["booking_version"]["maximum"] = Decimal("9007199254740991.0")

    assert fields(OLD, edit(bump)).fields == {"/booking_version": ["definition"]}


def test_booleans_and_integers_do_not_compare_equal():
    old = edit(lambda d: d["schema"]["properties"]["status"].update(deprecated=True))
    new = edit(lambda d: d["schema"]["properties"]["status"].update(deprecated=1))
    assert fields(old, new).fields == {"/status": ["definition"]}


def test_a_description_title_or_example_change_is_not_a_change():
    def annotate(doc):
        prop = doc["schema"]["properties"]["status"]
        prop.update(description="new words", title="T", examples=["confirmed"], default="confirmed")

    assert fields(OLD, edit(annotate)).fields == {}


def test_a_changed_shared_definition_marks_every_field_that_references_it():
    def widen(doc):
        doc["schema"]["$defs"]["id"]["pattern"] = "^[A-Z]"

    assert sorted(fields(OLD, edit(widen)).fields) == ["/booking_id", "/customer_id", "/event_id", "/property_id"]


def test_a_root_extension_change_marks_every_field_as_changed_whole_record():
    result = fields(OLD, load(CASES / "status-rule-extension" / "new.contract.yaml"), [("", "extension_changed")])
    assert result.whole_record and sorted(result.fields) == sorted("/" + n for n in OLD["schema"]["properties"])
    assert all("whole_record" in evidence for evidence in result.fields.values())


def test_a_change_to_undeclared_fields_reaches_no_column():
    result = fields(OLD, OLD, [("/*", "unknown_field_excluded")])
    assert result.fields == {} and result.undeclared is True


def test_a_finding_on_a_field_name_the_pointer_cannot_carry_is_unresolved():
    result = fields(OLD, OLD, [("<?3>", "field_name_unsupported_by_toolkit")])
    assert result.unresolved == [{"code": "field_name_unsupported", "id": "<?3>"}]


def test_a_finding_path_that_is_not_a_pointer_is_unresolved_not_a_crash():
    result = fields(OLD, OLD, [("status", "x_changed")])
    assert result.unresolved == [{"code": "field_name_unsupported", "id": "status"}]


def test_a_classification_pointer_names_its_field():
    result = fields(OLD, OLD, [("/classifications/~1customer_id", "classification_changed")])
    assert result.fields == {"/customer_id": ["classification_changed"]}


def test_metadata_findings_that_name_no_field_change_no_field():
    assert fields(OLD, OLD, [("/owner", "owner_changed"), ("/retention", "retention_changed")]).fields == {}


def test_a_requiredness_change_alone_counts():
    def optional(doc):
        doc["schema"]["required"].remove("currency")

    assert fields(OLD, edit(optional)).fields == {"/currency": ["required"]}


def test_a_contract_without_the_expected_shape_is_an_envelope_error():
    with pytest.raises(Exception) as caught:
        fields({"schema": {}}, OLD)
    assert getattr(caught.value, "code", None) == "envelope_invalid"
