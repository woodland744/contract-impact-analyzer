# Release checklist: every requirement and acceptance example mapped to its evidence

Each row names the tests that prove it (files, or `file::test`) and the evidence file that records the run. A row's
status is **passed**, **failed** or **pending**; `tests/test_release_checklist.py` pins every row's exact status, checks
that every cited test file and test exists, and that every R1-R19 and AE1-AE7 has exactly one row. The evidence files
are `docs/evidence/m1.md`, `m2.md` and `m3.md`.

| ID | What | Proven by | Evidence | Status |
|---|---|---|---|---|
| R1 | One offline command, optional queries and indicators | `tests/test_cli.py::test_a_change_that_reaches_something_exits_1_with_a_valid_json_report`, `tests/test_cases_e2e.py`, `tests/infra/test_check_readme.sh` and `scripts/check_readme.sh` (every command the README shows is run, `make readme-check`) | m3.md | **passed** |
| R2 | The pinned toolkit is run; its decision, codes and version are carried; error or invalid envelope exits 3 | `tests/test_toolkit_run.py`, `tests/test_toolkit_pin.py`, `tests/test_cli.py::test_a_toolkit_error_exits_3`, `tests/test_toolkit_run.py::test_a_contract_that_does_not_parse_names_its_role_and_the_loaders_code_before_the_toolkit_runs` | m1.md, m3.md | **passed** |
| R3 | Changed fields: differing definitions plus finding fields | `tests/test_changes.py` | m3.md | **passed** |
| R4 | Whole-record findings mark every field; `/*` reaches no bound column | `tests/test_changes.py`, `tests/test_cases_e2e.py::test_the_report_equals_the_hand_written_impact_and_the_replay` | m3.md | **passed** |
| R5 | Explicit binding; unbound or unsourced fields are unresolved | `tests/test_binding.py`, `tests/test_binding_fixture.py`, `tests/test_impact.py::test_a_changed_field_with_no_binding_is_unresolved_on_the_path_and_incomplete` | m1.md, m3.md | **passed** |
| R6 | Lineage covers every model, singular test and query; generic tests attach to their column | `tests/test_lineage_expected.py`, `tests/test_manifest.py`, `tests/test_queries.py` | m2.md | **passed** |
| R7 | Direct and indirect dependencies | `tests/test_lineage.py`, `tests/test_lineage_semantics.py` | m2.md | **passed** |
| R8 | Star expansion | `tests/test_lineage.py`, `tests/test_lineage_expected.py` | m2.md | **passed** |
| R9 | A documented subset; reason codes outside it | `tests/test_lineage_semantics.py`, `docs/supported-sql.md` | m2.md | **passed** |
| R10 | Unresolved on the impacted path: possibly impacted, downstream too, incomplete | `tests/test_impact.py`, `tests/test_cli.py::test_unresolved_lineage_on_the_path_exits_2_and_is_never_read_as_no_impact`, `tests/test_impact.py::test_an_unresolved_model_that_reads_a_reached_relation_by_its_name_is_on_the_path`, `tests/test_path_matrix.py` (decision 0008) | m3.md | **passed** |
| R11 | Query files resolve by relation name; named parameters | `tests/test_queries.py` | m2.md | **passed** |
| R12 | Versioned JSON report with the listed content, human text from the same record | `tests/test_report.py`, `tests/test_report_format.py`, `tests/test_cli.py::test_a_change_the_toolkit_does_not_call_compatible_is_warned_about_directly_after_the_headline`, `docs/report-format.md` | m3.md | **passed** |
| R13 | Same inputs, same bytes: no times, no absolute paths, fixed order | `tests/test_determinism.py`, `tests/test_report.py::test_the_record_has_no_time_and_no_absolute_path` | m3.md | **passed** |
| R14 | Exit codes 0/1/2/3, worst wins, Python's own never escape | `tests/test_cli.py`, `tests/test_impact.py::test_two_conditions_at_once_follow_the_precedence_incomplete_beats_impact_beats_nothing` | m3.md | **passed** |
| R15 | Errors name the input and rule only; escaped human output; safe parsers | `tests/test_canary.py`, `tests/test_report.py::test_human_text_escapes_line_separators_and_c1_controls_in_every_interpolated_value`, `tests/test_no_line_splitting.py` | m3.md | **passed** |
| R16 | Inputs vendored and pinned; manifest generator committed with a drift test | `tests/test_fixtures.py`, `tests/test_manifest_fixture.py`, `tests/infra/test_manifest_drift.sh` | m1.md | **passed** |
| R17 | Hand-written expectations first; independent replay that fails on a planted error | `tests/test_replay.py`, `tests/test_expectations_shape.py`, `tests/infra/test_oracle_isolation.sh` | m1.md, m2.md | **passed** |
| R18 | A case for each wrong rule a lineage tool plausibly follows | `tests/test_cases_e2e.py` (ten cases) | m3.md | **passed** |
| R19 | Everything in Docker under the workspace rules; no dbt in the runtime image | `tests/infra/test_check_compose.py`, `tests/infra/test_run_project.sh` | m1.md | **passed** |
| AE1 | Compatible optional `channel`: compatible, not landed, exit 0 | `tests/test_cases_e2e.py::test_real_changes_a_compatible_optional_channel_reaches_nothing_and_exits_0` | m3.md | **passed** |
| AE2 | Breaking required `channel`: toolkit blocks, analyzer exits 0 | `tests/test_cases_e2e.py::test_real_changes_a_breaking_required_channel_is_the_toolkits_verdict_and_reaches_nothing` | m3.md | **passed** |
| AE3 | A new `status` value is compatible and still reaches the `accepted_values` test | `tests/test_cases_e2e.py::test_real_changes_a_new_status_value_the_toolkit_calls_compatible_still_reaches_the_accepted_values_test` | m3.md | **passed** |
| AE4 | `property_id` pattern: fee models are not reached through it | `tests/test_cases_e2e.py::test_the_report_equals_the_hand_written_impact_and_the_replay` | m3.md | **passed** |
| AE5 | `emitted_at` pattern: landed, unread, exit 0 | `tests/test_cases_e2e.py::test_the_report_equals_the_hand_written_impact_and_the_replay` | m3.md | **passed** |
| AE6 | A planted star over the ledger: possibly impacted, incomplete, exit 2 | `tests/test_cases_e2e.py::test_the_report_equals_the_hand_written_impact_and_the_replay`, `tests/test_cli.py::test_unresolved_lineage_on_the_path_exits_2_and_is_never_read_as_no_impact` | m3.md | **passed** |
| AE7 | A money-unit change: `review_required` and the amount columns reached | `tests/test_cases_e2e.py::test_the_report_equals_the_hand_written_impact_and_the_replay` | m3.md | **passed** |

History: the rows were written at `1aba0e6` and their citations kept current through the review rounds; the commit each
evidence log ran on is stated in `docs/evidence/m3.md` (rounds 2 to 5: `06de3ca`, `a4e1983`, `b519d94`, `f7ea32f`). Round 5
changed no row: it untracked 484 uncited scratch files and added `tests/infra/test_tracked_files.sh`.

Release: merged to local master as `83ebd24`; `make ci` on a fresh clone of that commit passed (`m3-release-master-ci.log`, cited in
`docs/evidence/m3.md`). That log is cited there, not in a row.
