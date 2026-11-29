# Report format, version 1

`contract-impact` writes one record: JSON (`--format json`) or text rendered from that same record (`--format human`, the
default). The schema is `src/contract_impact/schemas/report.v1.json`; every report is validated against it before it is
written. The JSON has sorted keys, ASCII escapes and a final newline. It holds no time and no absolute path, so the same
inputs give the same bytes whatever the hash seed, time zone, locale or working directory.

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | complete, and nothing downstream is reached |
| 1 | complete, and something downstream is reached |
| 2 | incomplete: something on the impacted path could not be resolved |
| 3 | an input, configuration or run error |

The worst wins in the order 3, 2, 1, 0. Python's own exit codes never escape: an argument error (argparse's 2) and an
uncaught exception (Python's 1) are both reported as 3. A toolkit verdict never changes the exit code: a breaking change
that reaches nothing exits 0, because the toolkit, not this tool, judges compatibility (gate compatibility separately: README, "Using it in CI"). Assumptions never change it either.

## Fields

| Field | Content |
|---|---|
| `impact_version` | `1` |
| `tool_version` | this tool's version |
| `outcome` | `no_impact`, `impact`, `incomplete` or `error` |
| `exit_code`, `complete` | as above; `complete` is false when anything on the impacted path is unresolved |
| `toolkit` | the toolkit's `decision`, `compatible` (true only for `compatible`), `exit_code`, `tool_version` and `findings` (`path`, `code`), repeated unchanged; the human text prints a `WARNING` line after the headline when `compatible` is false |
| `compile` | the dbt version and manifest schema, and the compile `configuration` declared in the binding; only that configuration was analysed |
| `changed_fields` | each changed field with its `evidence` (`definition`, `required`, a toolkit finding code, `whole_record`) and where it `landing`s: `columns` (listed), `not_landed`, `unresolved` or `undeclared` |
| `impacted` | each reached node (`model:`, `test:` or `query:`) with its reached columns and, for each, the fields that reach it and whether `direct` or `indirect`; a path is direct only when every hop is |
| `possibly_impacted` | nodes whose lineage could not be resolved and that sit on the impacted path, or downstream of one: possibly impacted in all their columns |
| `unresolved` | every unresolved node or field with its `code` and whether it is `on_impacted_path`; only those on the path make the result incomplete |
| `assumptions` | the standing fan-out assumption: every left join of an impacted node that is not a row dependency, with its right alias, `read` flag, relations and key columns |
| `input_hashes` | SHA-256 of the old and new contract, manifest, binding and, when given, the indicators and the query files (names and hashes together) |
| `notices` | fixed statements of what the report is and is not |

An error report has `outcome` `error`, `exit_code` 3, and an `error` with only a `role` (which input) and a `code` (which
rule); an internal error adds the exception's type name. Nothing taken from an input is ever echoed.

## The assumption

A left join repeats a left row once per matching right row. The analysis assumes at most one match, so a change that only
multiplies rows through a join is not reported as reaching it. Every such join of an impacted node is listed under
`assumptions`, whether a column reads its right side (`read` true) or nothing does, and the human text carries a plain note.

## Codes

Codes are stable. The test `tests/test_report_format.py` fails when a code in this table is not raised by the source or the
source raises a code that is not in the table.

| Code | Where | Meaning |
|---|---|---|
| `usage_error` | error, role `command line` | an argument is missing, unknown or invalid |
| `internal_error` | error, role `analysis` | an unexpected exception; the report names its type only |
| `output_unwritable` | error, role `output` | the `--output` file could not be written; nothing partial is left |
| `report_invalid` | error, role `report` | the report did not validate against its schema |
| `envelope_invalid` | error, role `contracts` | the toolkit rejects a contract envelope |
| `toolkit_error` | error, role `toolkit` | the toolkit reports an error decision |
| `toolkit_failed` | error, role `toolkit` | the toolkit did not run, timed out or wrote no result |
| `toolkit_result_mismatch` | error, role `toolkit` | the toolkit's result is not version 1 or its exit code disagrees with its decision or the process |
| `invalid_binding` | error, role `binding` | the binding file is structurally wrong (see `docs/binding.md`) |
| `manifest_malformed` | error, role `manifest` | the manifest is not the expected dbt v12 shape |
| `manifest_version_unsupported` | error, role `manifest` | the manifest is not schema v12 |
| `manifest_cycle` | error, role `manifest` | the manifest's graph has a cycle |
| `not_a_directory` | error, role `queries` | `--queries` is not a directory |
| `too_many_files` | error, role `queries` | the queries directory holds too many entries |
| `unreadable` | error, or unresolved query | a file could not be read |
| `symlink` | unresolved query | a query file is a symbolic link and is not followed |
| `not_utf8` | unresolved query | a query file is not UTF-8 |
| `too_large` | unresolved query | a query file is over the size limit |
| `parse_error` | unresolved node | the SQL does not parse |
| `unknown_relation` | unresolved node | a relation is neither a manifest node nor a bound source |
| `unexpandable_star` | unresolved node | a `*` cannot be expanded from resolved columns |
| `unknown_column` | unresolved node | a column reference names a column its relation does not have |
| `unsupported_construct` | unresolved node | SQL outside the supported subset (`docs/supported-sql.md`) |
| `upstream_columns_unknown` | unresolved node | the SQL reads a model whose output column names were not available when it was analysed (a cycle through hard-coded names, or an upstream that could not publish its names) |
| `ambiguous_column` | unresolved node | an unqualified column could come from several relations |
| `not_a_query` | unresolved node | the compiled code is not a query |
| `unbound_field` | unresolved field | an old field has no binding entry |
| `unknown_source` | unresolved field | the binding names a source the manifest lacks |
| `field_name_unsupported` | unresolved field | a toolkit finding path names a field this tool cannot carry (`<?N>`) |

Loader errors for the contracts, manifest, binding and indicators use the toolkit loader's own codes (`not_found`,
`unsupported_extension`, `duplicate_key`, `invalid_yaml`, `invalid_json`, `too_large`, and so on) with the input's role.
The supported SQL subset and its reason codes are in `docs/supported-sql.md`; the binding file is in `docs/binding.md`.
