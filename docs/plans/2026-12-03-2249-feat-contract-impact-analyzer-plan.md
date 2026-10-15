---
title: Contract Impact Analyzer - Plan
type: feat
date: 2026-12-03
topic: contract-impact-analyzer
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-brainstorm
execution: code
---

# Contract Impact Analyzer - Plan

## Goal Capsule

- **Objective:** When a data contract changes, the reviewer gets a complete, checkable list of the downstream dbt models, columns, dbt tests and dashboard queries the change reaches, and is told plainly whenever that list cannot be complete.
- **Means:** one offline Python CLI that combines the released data-contracts-toolkit's compatibility result with column-level lineage parsed from a dbt project's compiled SQL.
- **Product authority:** the user's brief of 2026-12-03, relayed by the orchestrator. There is no requirement doc in `Docs/Requirements/DC/` for this project, and none is added (that tree is read-only). This plan is the source of truth.
- **Size constraint:** deliberately small: one CLI, no long-running services, three milestones, deterministic and offline. Scope discipline beats breadth; anything optional is a non-goal below.
- **Open blockers:** Q1-Q4 under Outstanding Questions need the user's answer (each has a recommended default) before planning.

---

## Product Contract

### Summary

A CLI takes an old and a new contract envelope and reports exactly what downstream reads the changed fields: models and columns, dbt tests, and dashboard metric queries, each marked as a direct (value) or indirect (filter, join, grouping) dependency.
It runs the pinned toolkit for the verdict, follows column lineage through the compiled dbt project, and never lets an unresolved part of the lineage read as "no impact".
Its proof is streaming-reference-platform's real booking-analytics project, with hand-written expected impact sets checked by an independent replay.

### Problem Frame

The toolkit answers whether old payloads stay valid under a new contract. For most real changes the answer is `review_required` (exit 2): a pattern, type, extension or semantics change. The toolkit stops there by design. A person must then work out, by reading SQL across 19 models, 13 tests and 7 dashboard queries, which outputs the change can alter. That review is slow and easy to get wrong in two directions.

It misses dependencies that are not projections. In `mart_booking_daily`, `bookings`, `cancelled_bookings` and `active_booking_value_minor` depend on `status` only through `WHERE` and `FILTER` clauses.

It also over-reports by name. `fct_booking_fee.property_id`, `fct_booking_fee.currency` and `mart_fee_daily.currency` share names with booking-contract fields but come from fee entries, not the booking ledger.

A change the toolkit calls compatible can still break downstream. Adding a `status` enum member passes the toolkit and fails the `accepted_values` test on `fct_booking.status`. Today nothing connects the contract change to that test.

The two released DC projects therefore do not yet work as a set: the toolkit judges the contract and the streaming project owns the SQL, but nothing reads one in terms of the other.

### Key Decisions

- **Lineage comes from the compiled dbt manifest, not raw model SQL.** dbt has already resolved refs, sources and macros there; rendering the project's custom Jinja ourselves would be fragile and project-specific. The analyzer never runs dbt. Governs R6, R16.
- **Column lineage only narrows the manifest's node graph; it never widens what is safe.** The node-level dependency graph that dbt records is a sound upper bound. Where column lineage cannot be resolved, the analyzer falls back to that bound. Governs R9, R10.
- **Two dependency kinds, direct and indirect.** A column that only filters, joins or groups still changes which rows a model returns. Leaving it out is the review gap this tool exists to close. Governs R7.
- **Completeness is judged only on the impacted path.** An unparseable model that no changed field can reach does not make the report incomplete. Governs R10, R14.
- **The analyzer reports impact; the toolkit keeps the compatibility verdict.** The report carries the toolkit's decision and codes unchanged. The analyzer adds reach, not a second compatibility judgement. Governs R2, R12.
- **Changed fields include compatible changes.** Without them, a compatible enum widening would read as "touches nothing" (Problem Frame). Governs R3.
- **Field-to-column binding is explicit (recommended, Q4).** Name matching is wrong in this very project (fee columns), so the binding file says which source columns hold each contract field. Governs R5.
- **Lineage is of the configuration that was compiled.** The streaming project compiles differently by `build_mode`. The fixture is compiled in `full` mode, and every report states the compile configuration it analysed. Multi-mode analysis needs a live database for dbt's introspection, so it is deferred. Governs R12, R16.
- **Inputs are vendored and pinned by hash.** The analyzer must not depend on where the released repos live, and those repos are read-only. Governs R16.

### Requirements

**Inputs and the change**

- R1. One command takes the old and new contract envelopes, a compiled dbt manifest, a field-to-column binding and, optionally, a directory of query files. It produces the report with no network access.
- R2. The analyzer runs the hash-pinned toolkit's compatibility check on the two envelopes and carries its decision, finding codes and tool version into the report (recommended, Q1). A toolkit `error`, or an invalid envelope, stops the analysis with exit 3.
- R3. The changed fields are every top-level field whose definition differs between old and new, with local `$defs` references inlined, plus every field a toolkit finding names (structural, semantics or classification).
- R4. A finding on the whole object (path `""`, or an unsupported construct at the root) marks every field as changed, labelled whole-record. A change to undeclared fields (`/*`) is reported as reaching no bound column.
- R5. The binding maps each field of the old contract to the source columns holding it, or declares it not landed. A field that exists only in the new contract and has no binding is reported as not landed. An old field with no binding, or a binding to a source the manifest lacks, is unresolved.

**Lineage**

- R6. Column lineage covers every manifest model and singular test, and every query file. A generic test is attached to the model column it tests.
- R7. Each dependency is direct when the output column's value is computed from it. It is indirect when it decides which rows or groups appear: filters, join conditions, grouping, aggregate filters, `DISTINCT ON`, and window partitioning or ordering.
- R8. `*` and `alias.*` expand from the upstream node's resolved output columns. Source columns are known only where SQL names them with a qualifier.
- R9. The supported SQL subset is documented. Anything outside it makes that node's lineage unresolved with a stable reason code: a parse failure, an unknown relation, a star that cannot be expanded, an ambiguous unqualified column, or compiled code that is not a query.
- R10. An unresolved node downstream of an impacted node (by the manifest's dependency graph) is reported as possibly impacted in all its columns, and so is everything downstream of it. Unresolved nodes off the impacted path are listed but do not affect completeness.
- R11. Query files resolve relations to manifest nodes by relation name, and accept psycopg named parameters. A relation that is neither a manifest node nor a bound source makes the query unresolved.

**Report and exit codes**

- R12. The report is a versioned JSON record, with human-readable text rendered from the same record. It holds the toolkit's decision and codes, the changed fields and their bound source columns, impacted nodes (model, test or query) with columns, dependency kind and the fields that reach them, unresolved items with reasons, a completeness flag, input hashes, and the compile configuration analysed.
- R13. The same inputs give the same bytes: no times, no absolute paths, and a fixed sort order.
- R14. Exit codes: 0 when the analysis is complete and nothing downstream is reached; 1 when it is complete and something is; 2 when it is incomplete on the impacted path; 3 on any input, configuration or run error. The worst wins in the order 3, 2, 1, 0 (recommended, Q2). Python's own exit codes never escape.
- R15. Errors name the input and the rule, never a value from it. Human output escapes non-printable and line-separator characters. JSON inputs go through a safe parser.

**Proof and packaging**

- R16. The streaming booking-analytics dbt project and metric queries (master 6ad319e), the v0.1.1 contracts and examples (branch `feat/v0.1.1-contracts`, c9d2c13) and the toolkit wheel (SHA-256 `9abb3144...c102e8`) are vendored with their origin and SHA-256 recorded. A committed generator compiles the manifest, and a drift test regenerates it byte for byte.
- R17. Expected lineage for every streaming model, test and query, and expected impact sets for the planted changes, are hand-written before the engine exists. An independent replay that never imports the analyzer recomputes the impact sets from the expected lineage, and fails when an error is planted in either (recommended, Q3).
- R18. The planted changes include a case for each wrong rule a lineage tool plausibly follows: projection-only lineage, name matching across sources, a landed field nobody reads, a new field that lands nowhere, a compatible change that breaks a test, a semantics-only change, and an unresolved model on the impacted path.
- R19. Everything runs in Docker under the workspace rules. The analyzer's runtime image contains no dbt; only the manifest generator does.

### Acceptance Examples

- AE1. **Covers R2, R5, R14.** Given the v0.1.1 compatible example (optional `channel` added), the toolkit says compatible, `channel` is reported as not landed, nothing downstream is reached, and the exit is 0.
- AE2. **Covers R2, R5, R14.** Given the v0.1.1 breaking example (`channel` required), the report carries the toolkit's `incompatible` and `required_added`, reports `channel` as not landed and nothing downstream reached, and exits 0. The toolkit, not the analyzer, blocks this change.
- AE3. **Covers R3, R6, R7, R14.** Given a `status` enum member added, the toolkit says compatible. The report still reaches `fct_booking.status` and its `accepted_values` test, and indirectly `mart_booking_daily` and its published view, and the `bookings`, `cancellation_rate`, `active_booking_value`, `daily_trend_booking` and `detail` queries. The exit is 1.
- AE4. **Covers R7, R18.** Given a changed `property_id` pattern, `fct_booking.property_id` is reached directly and `fct_booking.property_region` indirectly (join condition). `fct_booking_fee.property_id` and `mart_fee_daily` are not reached through `property_id`, because they read fee entries.
- AE5. **Covers R5, R14.** Given a changed `emitted_at` pattern, the binding lands it in the ledger, no model reads it, and the exit is 0.
- AE6. **Covers R9, R10, R14.** Given a planted model that selects `*` from the ledger source, downstream of a changed field, that model and everything downstream of it are reported as possibly impacted, completeness is false, and the exit is 2.
- AE7. **Covers R3, R12.** Given only the money unit of `amount_minor` changed in `semantics`, the toolkit says `review_required` with `semantics_changed`. The report reaches `amount_minor` through `fct_booking_event` and `fct_booking`, `active_booking_value_minor` in the mart, the `marts_reconcile` test, and the `active_booking_value`, `daily_trend_booking` and `detail` queries.

### Scope Boundaries

**Deferred for later**

- Lineage under the streaming project's `incremental` and `backfill` build modes (needs a live database for dbt introspection).
- An execution oracle that perturbs source data in PostgreSQL and observes which outputs change (Q3 alternative).
- Consuming a toolkit result file produced by an earlier CI step instead of running the toolkit (Q1 alternative).
- Highlighting literal comparisons against a changed enum (for example `status = 'cancelled'`) as a separate finding.
- Dimension-attribute and fee-entry contracts. Only the booking envelope is a toolkit contract today.
- A streaming-side CI step that runs the analyzer; the streaming repo is read-only here.

**Outside this product's identity**

- Judging compatibility: that stays with the toolkit.
- Running dbt, building models, or touching a warehouse.
- Non-dbt consumers of the stream, such as the Flink job, the loader or the producer.
- Lineage inside Python (the dashboard is covered through its SQL query files only).
- A general lineage catalogue, UI or long-running service.

### Dependencies / Assumptions

- The toolkit wheel is frozen at its released hash. A toolkit v0.1.1 would mean a new vendored wheel and a new pin here.
- The streaming v0.1.1 contracts are on an unmerged branch. The fixture pins commit c9d2c13 and does not follow later branch changes.
- Assumption, to confirm in planning: dbt 1.12.5 can compile the project in `full` mode without a database connection. If not, the generator gets a one-shot PostgreSQL container used only for compilation.

### Outstanding Questions

**Resolve Before Planning**

- Q1. How does the analyzer get the toolkit's verdict? Recommended: it runs the pinned toolkit itself on the two envelopes, so one command gives one consistent answer. Alternative: it consumes a result JSON from an earlier CI step, bound to the two files by their input hashes. That avoids a second toolkit run, but adds a stale-result check.
- Q2. Should "impact found" be its own exit code? Recommended: yes, exit 1 for a complete analysis that reaches something, so CI can flag a toolkit-compatible change that still reaches downstream (AE3). Alternative: impact is informational, and every complete analysis exits 0. Exit 2 (incomplete) and 3 (error) are the same either way.
- Q3. How strong must the proof be? Recommended: hand-written expected lineage and impact sets, an independent replay, and planted-change controls, with no database. Alternative: also an execution oracle on PostgreSQL that perturbs each source column and checks the changed outputs. That is stronger evidence against missed dependencies, but adds a test-only database and roughly one milestone.
- Q4. How are contract fields tied to source columns? Recommended: an explicit binding file, checked for completeness against the old contract (R5). Alternative: same-name matching by default with optional overrides. That needs less setup, but is wrong where names collide or differ.

**Deferred to Planning**

- Whether the fixture manifest can be compiled offline, or needs the one-shot database (Dependencies / Assumptions).
- The pinned SQL parser and how it handles the streaming SQL (`WITH RECURSIVE`, `DISTINCT ON`, aggregate `FILTER`, `->>`).
- How the analyzer reads contract envelopes safely: through the pinned toolkit's own loader or its own reader. Only the CLIs and the result JSON are the toolkit's documented interface.
- The report schema, reason codes and human layout.
- Milestone exit evidence, within three milestones: M1 foundation and pinned fixtures (Docker, vendored inputs, manifest generator, expected lineage and replay); M2 column lineage over the compiled project; M3 from contract change to impact report (CLI, exit codes, planted and real changes, release).

### Sources / Research

- data-contracts-toolkit: `docs/format.md` (result v1, exit codes, finding codes), `docs/compatibility-direction.md` (finding paths), `docs/supported-subset.md`, `docs/integration.md` (installing by hash), `src/data_contracts/policies.py` (metadata finding pointers), `src/data_contracts/compatibility.py:471-475` (a key whose old values are contained in the new ones gets no finding, so compatible changes are invisible in the result), `CONCEPTS.md`.
- streaming-reference-platform: `booking-analytics/dbt/` (models, `macros/run.sql`, `models/schema.yml`, `tests/`), `booking-analytics/sql/metrics/`, `database/migrations/0002_ingest.sql` (ledger columns), branch `feat/v0.1.1-contracts` `contracts/`.
- Learnings applied: `docs/solutions/test-failures/oracle-needs-cases-where-the-wrong-rule-disagrees.md` (streaming) shapes R18. `docs/solutions/design-patterns/compatibility-as-per-key-containment-where-review-never-hides-a-break.md` (toolkit) shapes R10 and R14. `docs/solutions/logic-errors/python-exit-codes-collide-with-the-decision-exit-codes.md` (toolkit) shapes R14. `docs/solutions/tooling-decisions/a-hash-pinned-reproducible-wheel-freezes-src-once-a-consumer-pins-it.md` (toolkit) shapes R16.
