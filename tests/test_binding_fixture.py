"""The streaming binding (KTD11, R5): every bound column is a column of `ingest.ledger` in the vendored
DDL, and every field of the baseline contract is bound. The check parses the DDL text itself."""

import json
import re
from pathlib import Path

from data_contracts import parser

REPO = Path(__file__).resolve().parents[1]
BINDING = json.loads((REPO / "fixtures" / "streaming" / "binding.json").read_bytes())
DDL = (REPO / "fixtures" / "streaming" / "ddl" / "0002_ingest.sql").read_bytes().decode("utf-8")
BASELINE = REPO / "fixtures" / "contracts" / "booking-event.baseline.contract.yaml"
# Whole-record columns: binding a field to them would make every field reach every model (docs/binding.md).
WHOLE_RECORD = {"payload", "envelope_hash", "business_hash"}


def table_columns(ddl, table):
    """The column names of `CREATE TABLE <table> (...)`: the first word of each top-level definition line."""
    start = ddl.index(f"CREATE TABLE {table} (")
    body = ddl[start:].split("\n);", 1)[0].split("\n")[1:]
    names = []
    for line in body:
        match = re.match(r"  ([a-z_]+)\s", line)
        if match and match.group(1) not in {"UNIQUE", "PRIMARY", "CHECK", "FOREIGN", "CONSTRAINT"}:
            names.append(match.group(1))
    return names


def baseline_fields():
    contract, _ = parser.load(str(BASELINE))
    return {f"/{name}" for name in contract["schema"]["properties"]}


def test_the_ddl_parse_finds_the_ledger_columns():
    columns = table_columns(DDL, "ingest.ledger")
    assert columns[:3] == ["event_id", "booking_id", "booking_version"]
    assert "payload" in columns and "kafka_offset" in columns and len(columns) == len(set(columns)) == 20


def test_every_bound_column_is_a_ledger_column():
    columns = set(table_columns(DDL, "ingest.ledger"))
    bound = {column for value in BINDING["fields"].values() if value != "not_landed" for column in value}
    assert bound and bound <= columns


def test_every_baseline_field_is_bound_and_nothing_else():
    assert set(BINDING["fields"]) == baseline_fields()
    assert len(BINDING["fields"]) == 13


def test_the_binding_names_the_streaming_ledger_and_its_compile_configuration():
    assert BINDING["binding_version"] == 1 and BINDING["contract"] == "booking_event"
    assert BINDING["source"] == {"source_name": "ingest", "table": "ledger"}
    assert BINDING["compile_configuration"] == {"build_mode": "full", "run_id": "impact_fixture"}
    assert set(BINDING) == {"binding_version", "compile_configuration", "contract", "fields", "source"}


def test_no_field_is_bound_to_a_whole_record_column():
    bound = {column for value in BINDING["fields"].values() if value != "not_landed" for column in value}
    assert not bound & WHOLE_RECORD


def test_the_streaming_binding_maps_each_field_to_its_same_named_column():
    assert BINDING["fields"] == {f"/{name}": [name] for name in (pointer[1:] for pointer in BINDING["fields"])}
