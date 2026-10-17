# Binding file

The binding says which source columns hold each field of a contract. Name matching is wrong in the
streaming project (`fct_booking_fee.property_id` and `.currency` share names with booking fields but
come from fee entries), so the binding is explicit, and a test checks it for completeness against
the old contract (plan KTD11, R5).

One JSON file binds one contract to one dbt source table:

| Key | Meaning |
|---|---|
| `binding_version` | `1` |
| `contract` | the `name` of the contract; a mismatch exits 3 with `invalid_binding` |
| `source` | `source_name` and `table` of the dbt source that holds the contract's fields |
| `compile_configuration` | short identifiers describing the dbt compile the manifest came from, echoed into every report as declared |
| `fields` | field pointer (`/status`) to a list of column names of that table, or to the string `not_landed` |

JSON, not YAML, so the standard-library replay oracle reads the same file.

## The streaming binding

`fixtures/streaming/binding.json` binds all 13 fields of `booking_event` to the same-named columns of
`ingest.ledger`. `tests/test_binding_fixture.py` checks every column against `CREATE TABLE
ingest.ledger` in the vendored `0002_ingest.sql`, and every baseline field against the binding.

`payload`, `envelope_hash` and `business_hash` are deliberately not bound. They hold the whole
record, so binding a field to them would make every field reach every model through `stg_ledger`'s
join. A field is reported as reaching a model only through the column that holds that field.

## Compile configuration

The streaming project compiles differently by `build_mode`. The fixture manifest is compiled in
`full` mode with `run_id` `impact_fixture`, and every report states these values. Analysis under
`incremental` and `backfill` needs a live database for dbt's introspection and is deferred.
