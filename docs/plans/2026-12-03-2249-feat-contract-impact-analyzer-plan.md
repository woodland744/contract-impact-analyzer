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
- **Means:** one offline Python CLI that runs the released data-contracts-toolkit for the verdict and follows column-level lineage through a dbt project's compiled manifest (KTD9, KTD12, KTD14).
- **Product authority:** the user's brief of 2026-12-03, relayed by the orchestrator, and the user's answers of the same day (Key Decisions). There is no requirement doc in `Docs/Requirements/DC/` for this project, and none is added (that tree is read-only). This plan is the source of truth; `CLAUDE.md` at the workspace root governs how it is built.
- **Size constraint:** deliberately small: one CLI, no long-running services, three milestones, deterministic and offline. A milestone that outgrows its toolkit counterpart cuts scope into Scope Boundaries; it never gains a fourth milestone.
- **Execution profile:** one implementer per milestone (`ce-work`, then `ce-simplify-code`, review, verification), all commands in Docker through the repo's `make` targets, on branch `feat/contract-impact-analyzer`. The orchestrator assigns the DC runner slot. The team lead runs `ce-compound` and updates `DC/STATUS.md` after each milestone.
- **Stop conditions:** two serious failed attempts at one exit check stop that milestone with evidence (workspace blocker rule 5). Stop M1 if the manifest cannot be compiled either offline or with the one-shot database (KTD5). Stop and ask the orchestrator if a fix would change product behavior in the Product Contract.
- **Open blockers:** none.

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
- **The analyzer runs the hash-pinned toolkit itself.** One command gives one consistent answer, with no stale-result check to build. (session-settled: user-approved — chosen over consuming a toolkit result file from an earlier CI step, bound by input hashes: one command and no stale-result risk; settled 2026-12-03.) Governs R2.
- **"Impact found" has its own exit code.** CI can flag a toolkit-compatible change that still reaches downstream (AE3). (session-settled: user-approved — chosen over treating impact as informational with exit 0 for every complete analysis: lets CI flag compatible-but-impactful changes; settled 2026-12-03.) Governs R14.
- **Proof without a database, within three milestones.** Hand-written expected lineage and impact sets, an independent replay and planted-change controls. (session-settled: user-approved — chosen over adding a PostgreSQL execution oracle that perturbs source columns: keeps the project small, no test database, no fourth milestone; settled 2026-12-03.) Governs R17, R18.
- **Field-to-column binding is explicit.** Name matching is wrong in this very project (fee columns), so the binding file says which source columns hold each contract field, checked for completeness against the old contract. (session-settled: user-approved — chosen over same-name matching with optional overrides: names collide across sources here; settled 2026-12-03.) Governs R5.
- **Lineage is of the configuration that was compiled.** The streaming project compiles differently by `build_mode`. The fixture is compiled in `full` mode, and every report states the compile configuration it analysed. Multi-mode analysis needs a live database for dbt's introspection, so it is deferred. Governs R12, R16.
- **Inputs are vendored and pinned by hash.** The analyzer must not depend on where the released repos live, and those repos are read-only. Governs R16.

### Requirements

**Inputs and the change**

- R1. One command takes the old and new contract envelopes, a compiled dbt manifest, a field-to-column binding and, optionally, a directory of query files and the indicator manifest the toolkit needs for contracts that list quality indicators. It produces the report with no network access.
- R2. The analyzer runs the hash-pinned toolkit's compatibility check on the two envelopes and carries its decision, finding codes and tool version into the report. A toolkit `error`, or an invalid envelope, stops the analysis with exit 3.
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
- R14. Exit codes: 0 when the analysis is complete and nothing downstream is reached; 1 when it is complete and something is; 2 when it is incomplete on the impacted path; 3 on any input, configuration or run error. The worst wins in the order 3, 2, 1, 0. Python's own exit codes never escape.
- R15. Errors name the input and the rule, never a value from it. Human output escapes non-printable and line-separator characters. JSON inputs go through a safe parser.

**Proof and packaging**

- R16. The streaming booking-analytics dbt project and metric queries (master 6ad319e), the v0.1.1 contracts and examples (branch `feat/v0.1.1-contracts`, c9d2c13) and the toolkit wheel (SHA-256 `9abb3144...c102e8`) are vendored with their origin and SHA-256 recorded. A committed generator compiles the manifest, and a drift test regenerates it byte for byte.
- R17. Expected lineage for every streaming model, test and query, and expected impact sets for the planted changes, are hand-written before the engine exists. An independent replay that never imports the analyzer recomputes the impact sets from the expected lineage, and fails when an error is planted in either.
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
- An execution oracle that perturbs source data in PostgreSQL and observes which outputs change (declined by the user for this release).
- Consuming a toolkit result file produced by an earlier CI step instead of running the toolkit (declined by the user for this release).
- Highlighting literal comparisons against a changed enum (for example `status = 'cancelled'`) as a separate finding.
- Dimension-attribute and fee-entry contracts. Only the booking envelope is a toolkit contract today.
- A streaming-side CI step that runs the analyzer; the streaming repo is read-only here.

**Outside this product's identity**

- Judging compatibility: that stays with the toolkit.
- Running dbt, building models, or touching a warehouse.
- Non-dbt consumers of the stream, such as the Flink job, the loader or the producer.
- Lineage inside Python (the dashboard is covered through its SQL query files only).
- A general lineage catalogue, UI or long-running service.

**Considered and not built (plan-time cuts that keep three milestones)**

- A distributable wheel or package index entry. The tool runs from this repo's image; a reproducible wheel would add the toolkit's build-and-pin machinery (its KTD11, KTD41). Revisit when a second repository consumes the analyzer.
- A per-node parse deadline against pathological SQL. The manifest comes from the reviewer's own dbt build, and a hang shows up as a CI timeout; revisit if manifests from untrusted parties are ever analysed. Tests still run the CLI with a hard timeout (KTD19).
- Ephemeral models, snapshots and seeds as lineage nodes. The streaming project has none; on the impacted path they are reported as `unsupported_node` (unresolved), never skipped.
- Bindings that spread one contract over several source tables, and nested contract fields (the toolkit subset has scalar top-level fields only).
- A `--policy` passthrough to the toolkit. The default policy is the one streaming uses.
- Manifest schemas other than v12, which dbt-core 1.12 writes. Others are refused (exit 3).
- A locale-invariance proof. The analyzer does nothing locale-sensitive; determinism is proven across hash seeds and time zones only (KTD20).

**Deferred to Follow-Up Work**

- None. All in-scope work fits the three milestones.

### Dependencies / Assumptions

- The toolkit wheel is frozen at its released hash. A toolkit v0.1.1 would mean a new vendored wheel, a new pin here, and a rerun of the toolkit-loader contract test (KTD8).
- The streaming v0.1.1 contracts are on an unmerged branch. The fixture pins commit c9d2c13 and does not follow later branch changes. The vendored wheel is copied from that branch's `vendor/` directory, because the toolkit repo does not track `dist/`.
- Offline compilation of the manifest is decided in KTD5. Its fallback is a one-shot database used only by the generator.

### Sources / Research

- data-contracts-toolkit: `docs/format.md` (result v1, exit codes, finding codes), `docs/compatibility-direction.md` (finding paths), `docs/supported-subset.md`, `docs/integration.md` (installing by hash), `src/data_contracts/policies.py` (metadata finding pointers), `src/data_contracts/compatibility.py:471-475` (a key whose old values are contained in the new ones gets no finding, so compatible changes are invisible in the result), `CONCEPTS.md`.
- streaming-reference-platform: `booking-analytics/dbt/` (models, `macros/run.sql`, `models/schema.yml`, `tests/`), `booking-analytics/sql/metrics/`, `database/migrations/0002_ingest.sql` (ledger columns), branch `feat/v0.1.1-contracts` `contracts/` and `vendor/`.
- Learnings applied: `docs/solutions/test-failures/oracle-needs-cases-where-the-wrong-rule-disagrees.md` (streaming) shapes R18. `docs/solutions/design-patterns/compatibility-as-per-key-containment-where-review-never-hides-a-break.md` (toolkit) shapes R10 and R14. `docs/solutions/logic-errors/python-exit-codes-collide-with-the-decision-exit-codes.md` (toolkit) shapes R14. `docs/solutions/tooling-decisions/a-hash-pinned-reproducible-wheel-freezes-src-once-a-consumer-pins-it.md` (toolkit) shapes R16. `docs/solutions/security-issues/oracle-isolation-walk-must-judge-content-not-names.md` (streaming) and `docs/solutions/security-issues/oracle-content-walk-skips-dev-so-the-mount-table-must-be-checked.md` (toolkit) shape KTD18.
- External (2026-12-03): sqlglot 30.37.0 on PyPI (pure-Python wheel, MIT, Python 3.9+, near-daily releases with breaking changes); `sqlglot.lineage` follows projections only, and the request for predicate lineage (sqlglot issue 7694) was closed as not planned; sqlglot's postgres tests cover `WITH RECURSIVE` with a column list, `DISTINCT ON`, aggregate `FILTER`, `->>`, `AT TIME ZONE`, `IS NOT DISTINCT FROM`, `USING` and `%(name)s`. dbt docs say `compile` needs a connection, while dbt-core 1.12.5 opens connections lazily and `--no-introspect` plus `--no-populate-cache` skip every metadata query; manifest schema v12 carries `generated_at`, `invocation_id`, `invocation_started_at`, `run_started_at`, `env`, `user_id` and per-node `created_at`, which change per run.

---

## Planning Contract

### Product Contract preservation

Changed: R1 — it now names the optional indicator manifest. The toolkit refuses contracts that list quality indicators without one, and the streaming contracts list three. This clarifies an input; the scope is unchanged. The brainstorm's Outstanding Questions are resolved by KTD5, KTD8, KTD12 and KTD15 and removed. The third Dependencies / Assumptions bullet now points to KTD5. All R, AE and Key Decision IDs and meanings are otherwise unchanged.

### Key Technical Decisions

- KTD1. **One Python base, three images, hash-locked.** All images build from `python:3.12-slim-trixie@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1`, the digest the toolkit and streaming already run.
  - `dev` holds the analyzer's runtime and test dependencies: sqlglot 30.37.0, the vendored toolkit wheel (which brings ruamel.yaml 0.19.1 and jsonschema 4.26.0), and pytest 9.1.1.
  - `gen` holds only dbt-core 1.12.5 and dbt-postgres 1.11.0, streaming's pins (R19).
  - `oracle` holds the standard library only.
  - Locks (`requirements.lock`, `requirements-gen.lock`) are compiled with hashes inside a container and installed with `--require-hashes`. `docs/decisions/0001-toolchain-pins.md` records each pin.
  - sqlglot is pinned to the exact version, without the `[c]` or `[rs]` extras, because its AST changes between near-daily releases.
- KTD2. **Compose: project `dc-contract-impact-analyzer`, three services.**
  - `dev` (profile `tools`, 1.00 CPU / 1280 MiB) mounts the repo.
  - `gen` (profile `gen`, 1.00 CPU / 1024 MiB, `network_mode: none`) mounts the vendored dbt project and `gen/` read-only, plus one writable output directory under the git-ignored `build/`.
  - `oracle` (profile `tools`, 0.20 CPU / 256 MiB) mounts exactly `oracle/`, `tests/expected/`, `tests/cases/` and `fixtures/streaming/binding.json`, all read-only.
  - Every service sets `memswap_limit` equal to `mem_limit`, runs as `${UID}:${GID}` with `init: true`, and carries the labels `jobs.team: dc`, `jobs.repo: contract-impact-analyzer` and `jobs.run` (the owner token). Images also carry `jobs.tree` (the git tree hash).
  - `gen` runs alone. `dev` plus `oracle` is 1.20 CPUs / 1536 MiB, inside the track's 3 CPUs / 5 GiB.
- KTD3. **Reuse the toolkit's proven infrastructure rather than rebuilding it.** Adapt these from data-contracts-toolkit master 4eb0df4, recording each file's origin and SHA-256 in `docs/decisions/0002-infra-provenance.md`:
  - `scripts/check_compose.py`, `facts.py`, `docker_facts.sh`, `run_project.sh`, `lib_teardown.sh`, `run_exclusive.sh`, `scratch.sh`, `controls.sh`, `evidence.py`;
  - `oracle/check.py` and `oracle/manifest.py`;
  - `tests/test_text_hygiene.py`, `tests/test_no_line_splitting.py` and `tests/infra/*`.

  The workspace rules require two checks the toolkit lacks, so add both, following streaming's checker (its KTD45): the container-identity baseline (Id, State.StartedAt against a baseline taken at stack start) and the image `jobs.tree` label matching HEAD's tree.
- KTD4. **Fixtures are vendored by a host script from pinned git objects.** `scripts/vendor_fixtures.sh` copies with `git -C <repo> show <ref>:<path>` only; it never checks out, never switches branches and never writes to the source repos. Per file it records the repo name, ref, source path, target path and SHA-256 in `fixtures/SOURCES.json`. It copies:
  - streaming 6ad319e: `booking-analytics/dbt/{dbt_project.yml,models/**,macros/**,tests/**}`, `booking-analytics/sql/metrics/*.sql` and `database/migrations/0002_ingest.sql`;
  - streaming c9d2c13: `contracts/booking-event.baseline.contract.yaml`, `contracts/examples/{compatible,breaking}/booking-event.contract.yaml`, `contracts/quality-indicators.yaml` and `vendor/data_contracts_toolkit-0.1.0-py3-none-any.whl`.

  Streaming's `profiles.yml` is not vendored; the generator has its own (KTD5).
- KTD5. **The manifest is compiled offline, with a one-shot database as the only fallback.** `gen` runs `dbt --no-populate-cache compile --no-introspect` with `--vars '{run_id: impact_fixture}'`, so `build_mode` keeps its default of `full`, and with `DO_NOT_TRACK=1`, under `network_mode: none`. `gen/profiles.yml` points at the reserved address 192.0.2.1 with a literal non-secret password. Its `dbname: booking` and `schema: wh` match streaming's defaults, so relation names match the metric SQL.

  The first M1 exit check proves this route. If dbt still needs a connection, add a `pg-gen` service (profile `gen`, empty PostgreSQL, started and removed by the generator run) and record the change as a KTD5 amendment in the same commit. The amendment replaces `gen`'s `network_mode: none` with one compose network marked `internal: true`, shared only by `gen` and `pg-gen`, with no published ports. `gen` and `pg-gen` then run together within the track budget. The `gen_network` negative control and U3's isolation record change to assert that internal-only network and a failing outside connect, instead of only `lo`.
- KTD6. **The committed manifest is dbt's own output with volatile fields fixed.**
  1. Set `metadata.generated_at`, `invocation_id`, `invocation_started_at` and `run_started_at` to fixed constants, `metadata.env` to `{}`, `metadata.user_id` to null, and every `created_at` to 0.
  2. Fail the generation, rather than rewrite, if any string still contains the container's project path.
  3. Write with sorted keys, ASCII escapes and a final newline.

  The analyzer reads only the fields it needs (KTD7), so these values never change a report.
- KTD7. **Manifest reading is narrow and fails closed.**
  - The manifest goes through the toolkit loader (KTD8) with larger size and depth limits.
  - Only `metadata.dbt_schema_version` = manifest v12 is accepted. Anything else exits 3 with `manifest_version_unsupported`.
  - Read only: node `unique_id`, `resource_type`, `compiled_code`, `depends_on.nodes`, `relation_name`, `test_metadata`, `attached_node`, and the `sources` entries.
  - A model or singular test with null `compiled_code` is unresolved with `not_compiled`. Seeds, snapshots, analyses and ephemeral models are `unsupported_node`.
- KTD8. **The toolkit's loader parses every structured input; its CLI gives the verdict.** Contracts, the binding and the manifest are read with `data_contracts.parser.load` from the hash-pinned wheel. That loader refuses tags, duplicate keys, NaN and lone surrogates, and keeps numbers exact. It is internal toolkit code, but the wheel's hash freezes it.

  A contract test pins the behavior we rely on, so a re-pin fails loudly if it changes: `1.0` is a Decimal and `1` an int; tags and duplicate keys are refused.

  Rejected: our own YAML reader (it would re-implement a hardened parser), and ruamel's safe loader (it reads decimals as floats, which breaks typed comparison, KTD10).
- KTD9. **The analyzer runs the toolkit CLI on private copies and binds the result (Governs R2).** Instantiates the Key Decision "The analyzer runs the hash-pinned toolkit itself" (session-settled: user-approved — chosen over consuming a toolkit result file from an earlier CI step: one command and no stale-result risk).
  1. Copy OLD, NEW and the indicator manifest into a private `mkdtemp` and hash the copies. Every later step reads only the copies.
  2. Run `data-contract compatibility old new [--indicators f] --format json --output result.json` as a subprocess with a 60 s timeout.
  3. Require all of these: `result_version` 1; `operation` compatibility; and the subprocess exit code equal to `exit_code` and to the decision's mapped code. The toolkit only ever sees the private copies, so its echoed `input_hashes` are not re-checked; the report's `input_hashes` are the copies' own hashes.
  4. Map failures: a malformed or mismatched result exits 3 with `toolkit_result_mismatch`, and a timeout or failed start with `toolkit_failed`. Decision `invalid` gives `envelope_invalid` and decision `error` gives `toolkit_error`, both exit 3.
  5. Remove only the directory this run created, after closing every descriptor.
- KTD10. **Changed fields are a typed comparison plus the toolkit's findings (R3, R4).**
  1. For each top-level property in old ∪ new, inline `#/$defs/<name>` (the toolkit subset guarantees leaf definitions).
  2. Drop the annotation keywords: `title`, `description`, `$comment`, `examples`, `default`, `readOnly` and `writeOnly`.
  3. Compare canonical forms that keep int, Decimal, bool and string distinct, per the workspace JSON-equality rule. A requiredness change also counts.
  4. Add the fields the toolkit's findings name:
     - `/name` is that field. Escaped metadata pointers such as `/semantics/money/~1amount_minor` and `/classifications/~1x` map to their unescaped field.
     - Path `""`, a root `unsupported` or a root `x-*` change marks every field whole-record.
     - `/*` reaches no column.
     - A `<?N>` path (a name that does not look like a field) is unresolved as `field_name_unsupported`.

  Each changed field lists its evidence: `definition`, `required`, and the toolkit codes.
- KTD11. **The binding is one JSON file for one source table (R5).** It holds `binding_version` 1, the `contract` name, the dbt `source` (`source_name`, `table`), a `compile_configuration` map, and `fields`. Each entry under `fields` maps a field pointer to a list of column names, or to the string `not_landed`.
  - Structural problems exit 3 with `invalid_binding`: unknown keys, a contract-name mismatch, a field in neither contract, or a malformed name.
  - The R5 cases are unresolved: `unbound_field` and `unknown_source`.
  - `compile_configuration` keys and values are short identifiers, echoed into the report as declared.

  JSON, not YAML, so the standard-library replay can read the same file.

  The streaming binding maps all 13 fields to their same-named `ingest.ledger` columns. A test checks each column against the vendored `0002_ingest.sql`.

  `payload`, `envelope_hash` and `business_hash` are not bound. They hold the whole record, so binding them would make every field reach every model through `stg_ledger`'s join. Recorded in `docs/binding.md`.
- KTD12. **Lineage is our own scope walk over sqlglot's qualified AST (R6-R9).**
  - **Parsing.** Use sqlglot 30.37.0 with the postgres dialect. Each node must parse to exactly one query: a SELECT or a set operation of SELECTs, optionally under WITH. Anything else, such as a `Command`, is `not_a_query`. `INTERSECT` and `EXCEPT` are outside the subset (`unsupported_construct`).
  - **Qualifying.** `qualify` runs with a schema built from the upstream nodes' resolved output columns, with validation on. An ambiguous column gives `ambiguous_column`, an unknown one `unknown_column`. A star over a relation without known columns, such as a source, gives `unexpandable_star`.
  - **Failures.** Any exception while parsing or qualifying, including `RecursionError`, gives `parse_error` for that node, and the exception's message is never kept.
  - **Classification.** The walk uses `build_scope` and the rules in the High-Level Technical Design table, not `sqlglot.lineage`, which follows projections only.
  - **Left joins (instantiates R7).** A left join's condition is indirect only for the columns taken from its right side. Row multiplication from several right matches is not modelled.
  - **Recursive CTEs.** sqlglot binds a self-reference to the base branch only, so a recursive CTE's column dependencies are iterated to a fixpoint.
  - **Unresolved nodes still publish their column names.** A node that parses but fails qualification or classification keeps the output column names of its outermost projection (stars there expanded from resolved upstream outputs), with no column edges, so stars over it downstream still expand. Only a node whose output names cannot be determined makes downstream stars `unexpandable_star`. The node itself stays unresolved, and KTD14's node-level fallback still covers everything downstream of it when it is on the path. Without this rule, one unresolved node would cascade through every `this_run()` star (`(select * from <relation> ...)`) below it.
- KTD13. **Relations resolve by schema and name.** `relation_name` values (for example `"booking"."published"."mart_booking_daily"`) are unquoted into (database, schema, name). A table reference in a model, test or query resolves when exactly one manifest node or source matches its schema and name; the database is ignored. Anything else is `unknown_relation` (R11).
- KTD14. **Impact is a closure with a node-level fallback (R10).**
  1. Start from the bound source columns of the changed fields.
  2. Follow the column edges. A path's kind is direct only if every hop is direct. When a field reaches a column through several paths, the column's kind for that field is direct if any path is all-direct, otherwise indirect. `lineage.json` likewise holds one kind per (output column, upstream column) pair with direct winning, and the replay applies the same rule.
  3. An unresolved node reachable through `depends_on` from a reached node, or from the bound source, is possibly impacted in full, and so is everything downstream of it. A query's dependencies are the relations named in its parse tree, even when qualification fails. A query whose relations cannot be determined (parse failure, unreadable, over a cap, not UTF-8) is on the impacted path whenever at least one changed field is landed in a bound column.
  4. A generic test is reached when its attached column is reached, or any column when it has no `column_name`. A singular test or query is reached when any of its dependencies is.
  5. The report is complete when no unresolved node lies on the impacted path and no changed field is unresolved. Every field under a whole-record change counts as changed. Unresolved fields that are not changed are listed under `unresolved` with `on_impacted_path` false, as unresolved nodes off the path are.

  Exit codes follow R14.
- KTD15. **The report is `impact_version` 1, schema-checked before it is written (R12, R13).**
  - Top-level fields: `impact_version`, `tool_version`, `outcome` (`no_impact`, `impact`, `incomplete` or `error`), `exit_code` and `complete`.
  - `toolkit` holds the decision, exit code, tool version and findings as path and code only.
  - `compile` holds the dbt version, the manifest schema and the binding's `compile_configuration`.
  - `changed_fields` lists each field with its evidence and its source columns, or `not_landed`.
  - `impacted` lists each node with its kind and columns; each column lists the fields that reach it and the kind.
  - `possibly_impacted`, `unresolved` (each with `code` and `on_impacted_path`), `input_hashes` and fixed `notices` complete the record.
  - Keys and lists are sorted, the JSON is ASCII-escaped, and the report is validated against `src/contract_impact/schemas/report.v1.json` with the jsonschema the toolkit already brings.
  - `--output` writes through a new file in the same directory, fsynced and renamed into place, as the toolkit does; a failed write exits 3 with `output_unwritable`.
  - Human text is rendered from the record with every C* and Z* character escaped.
  - `docs/report-format.md` lists every field and code.
- KTD16. **CLI shape.** The command is `contract-impact OLD NEW --manifest M --binding B [--queries DIR] [--indicators F] [--format human|json] [--output FILE]`; `python -m contract_impact` runs the same thing. Errors and exit codes:
  - argparse errors exit 3 with `usage_error`, and any uncaught exception exits 3 with `internal_error`, naming the exception type only.
  - If even that report cannot be built, one fixed line goes to stderr and the exit is 3.
  - Errors print the input role and code only (R15).
- KTD17. **Query files are read defensively.** The `--queries` directory is walked in sorted order without following symlinks, taking `.sql` regular files only, at most 1,000 files of up to 1 MiB each, decoded as strict UTF-8. Each file becomes a node `query:<relative path>`.
- KTD18. **Proof: expectations first, replayed by an isolated oracle (R17, R18).** Instantiates the Key Decision "Proof without a database" (session-settled: user-approved — chosen over a PostgreSQL execution oracle: keeps the project small, no test database, no fourth milestone).
  - **Files.** `tests/expected/lineage.json` (per node: its `depends_on`, its output columns, each with its upstream columns and kind, and its row-level dependencies) and `tests/cases/<case>/` (the new contract, `case.json` with the hand-declared changed fields, and `expected-impact.json`) are written by hand.
  - **Commit order.** They are committed in M2 before any lineage source file exists; a host test checks the commit order.
  - **Replay.** `oracle/replay.py` (standard library only) recomputes every case's impact from the binding and the expected lineage. It runs in the `oracle` service, which never sees `src/`. A content walk with an allowlist proves the isolation, and a compose-check rule pins the service's mounts exactly.
  - **Engine checks.** The engine must equal the expected lineage (M2), and the CLI must equal each case's expected impact and declared changed fields (M3).
- KTD19. **Controls and timeouts.** Each milestone has `scripts/m<N>_controls.sh`, run in a scratch clone. Each control mutates one target that must occur exactly once (a host test checks this). The runner asserts the failing test ID and the assertion or exception type for each control. End-to-end tests run the CLI as a subprocess with a hard timeout of 120 s.
- KTD20. **Determinism is proven, not assumed.** Report bytes are compared across `PYTHONHASHSEED` 0 and 1 and `TZ` UTC and Asia/Kolkata. sqlglot keeps some column sets in hash order, so every emitted list is sorted.
- KTD21. **Branch and release.** Work happens on `feat/contract-impact-analyzer`. The release is a merge to local master after the release review: no tag, no wheel, no push. `pyproject.toml` carries version 0.1.0 and the console script `contract-impact`.

### High-Level Technical Design

Data flow of one run (KTD9, KTD10, KTD12, KTD14):

```mermaid
flowchart TB
  A[OLD, NEW, indicators] --> B[private copies + hashes]
  B --> C[toolkit CLI: data-contract compatibility]
  C --> D[bound result: decision, findings]
  B --> E[toolkit loader: typed field comparison]
  D --> F[changed fields]
  E --> F
  G[binding.json] --> H[bound source columns]
  F --> H
  I[manifest.json] --> J[node graph + compiled SQL]
  K[query files] --> J
  J --> L[per-node scope walk: direct and indirect edges]
  H --> M[closure with node-level fallback]
  L --> M
  M --> N[report v1: JSON and human text, exit code]
```

Dependency classification per scope (KTD12; directional, the supported-SQL doc is authoritative once written):

| Where the column appears | Applies to | Kind |
|---|---|---|
| Projection expression, including CASE conditions and function or aggregate arguments | that output column | direct |
| WHERE, HAVING, GROUP BY | every output column of the scope | indirect |
| Inner, cross or full join condition (`ON`, `USING`) | every output column | indirect |
| Left join condition | columns from the right side only | indirect |
| `DISTINCT ON` expressions; `ORDER BY` when the select has `DISTINCT ON`, `LIMIT` or `OFFSET` | every output column | indirect |
| Aggregate `FILTER (WHERE ...)` | that aggregate's output column | indirect |
| Window `PARTITION BY` / `ORDER BY` | that window expression's output column | indirect |
| `UNION ALL` | output column i takes column i of every branch with that branch's kinds; each branch's row-level dependencies apply to every output column | per branch |
| `UNION` (distinct) | as `UNION ALL`, and every output column also depends indirectly on every branch column | indirect |
| Subquery in WHERE or HAVING (correlated or not) | every output column; all its dependencies become indirect | indirect |
| Reading any column of relation R | inherits R's row-level dependencies (right-side-only for a left-joined R) | indirect |
| Composition across hops | direct only when every hop is direct | — |

Exit code from the closure (R14):

```mermaid
flowchart TB
  S[run] --> E{input, config or toolkit error?}
  E -->|yes| X3[exit 3]
  E -->|no| U{unresolved field or node on the impacted path?}
  U -->|yes| X2[exit 2]
  U -->|no| I{any model, test or query reached?}
  I -->|yes| X1[exit 1]
  I -->|no| X0[exit 0]
```

### Output Structure

```text
contract-impact-analyzer/
  Dockerfile, compose.yaml, Makefile, pyproject.toml
  requirements.in, requirements.lock, requirements-gen.in, requirements-gen.lock
  src/contract_impact/          cli, toolkit_run, changes, binding, manifest, lineage, queries, impact, report, schemas/report.v1.json
  gen/                          compile_manifest.py, normalise_manifest.py, profiles.yml
  oracle/                       replay.py, check.py, manifest.py, README.md
  fixtures/SOURCES.json
  fixtures/streaming/           dbt/ (vendored), sql/metrics/ (vendored), ddl/0002_ingest.sql, manifest.json (generated), binding.json
  fixtures/contracts/           baseline, compatible, breaking, quality-indicators (vendored)
  vendor/                       data_contracts_toolkit-0.1.0-py3-none-any.whl
  tests/                        unit and e2e tests, expected/lineage.json, cases/<case>/, infra/
  scripts/                      vendor_fixtures.sh, check_compose.py, run_project.sh, m1..m3 controls, evidence.py, ...
  docs/                         plans/, decisions/, evidence/, report-format.md, supported-sql.md, binding.md
```

### Assumptions

- The left-join rule (KTD12) is the intended semantics; AE4 already implies it. A reviewer who needs fan-out from duplicate right matches reported would need a rule change.
- `ORDER BY` without `DISTINCT ON`, `LIMIT` or `OFFSET` is not a dependency, because it changes neither the values nor the set of rows.
- One binding per contract, naming one source table, covers the streaming project (KTD11).
- A generic test without `column_name` is reached when any column of its model is reached (KTD14).

### Risks & Dependencies

| Risk | Mitigation |
|---|---|
| dbt opens a connection despite the two flags | The first M1 check proves the route; the KTD5 fallback adds only an empty one-shot database for the generator |
| sqlglot cannot qualify a streaming construct, such as `fee_decision`'s recursive CTE with three `USING` left joins | The node becomes unresolved with a code, which is honest output. Because unresolved nodes still publish their column names (KTD12), `fct_booking_fee` and `unresolved_keys`, which read `fee_decision` through `this_run()` stars and also depend on `fct_booking`, stay resolved; otherwise they would sit unresolved on most booking changes' path and turn AE3, AE4 and AE7 into exit 2. `fee_decision` itself reads fee entries only, so it is off the booking contract's path. The implementer gets two attempts, then records the construct in `docs/supported-sql.md` and the expectation, and reports it |
| Hand-written expectations contain an error | The engine and the replay are two independent readings; every disagreement is decided by rereading the SQL, and the decision is recorded in the commit |
| The toolkit loader (internal API) changes at a re-pin | The KTD8 contract test fails at the re-pin |
| M1 grows past the toolkit's M0 | Infrastructure is adapted, not rebuilt (KTD3). Cuts go to "Considered and not built" |
| A sqlglot upgrade changes the AST | Exact pin (KTD1); the expected-lineage equality test catches any drift |

### Deferred to Implementation

- Exact module boundaries and helper names inside `src/contract_impact/`.
- Whether sqlglot's `qualify` needs per-node options, such as `expand_alias_refs`, to handle `distinct on (...) *` and `USING` chains in the streaming SQL. The expectations decide what counts as correct.
- The final list of reason codes beyond those named in KTD7-KTD16, recorded in `docs/report-format.md` with the test that pins the table.

---

## Implementation Units

| U-ID | Title | Key files | Depends on |
|---|---|---|---|
| U1 | Scaffold, images, compose and checks | `Dockerfile`, `compose.yaml`, `Makefile`, `scripts/check_compose.py` | — |
| U2 | Vendored fixtures and binding | `scripts/vendor_fixtures.sh`, `fixtures/`, `vendor/` | U1 |
| U3 | Offline manifest generator | `gen/`, `fixtures/streaming/manifest.json` | U1, U2 |
| U4 | Expected lineage and change cases | `tests/expected/lineage.json`, `tests/cases/` | U3 |
| U5 | Isolated replay oracle | `oracle/replay.py`, `oracle/check.py` | U4 |
| U6 | Manifest reader and node graph | `src/contract_impact/manifest.py` | U3, U4 |
| U7 | Column lineage engine | `src/contract_impact/lineage.py` | U6 |
| U8 | Query files | `src/contract_impact/queries.py` | U7 |
| U9 | Change detection and toolkit run | `src/contract_impact/toolkit_run.py`, `changes.py`, `binding.py` | U2, U4 |
| U10 | Impact closure, report and CLI | `src/contract_impact/impact.py`, `report.py`, `cli.py` | U7, U8, U9 |
| U11 | End-to-end cases, docs and release | `tests/test_cases_e2e.py`, `docs/`, `scripts/m3_controls.sh` | U5, U10 |

### Milestone M1 — Foundation and pinned fixtures

### U1. Scaffold, images, compose and checks

- **Goal:** a repo where every command runs in Docker under the workspace rules, checked by a compose checker with rendered negative controls.
- **Requirements:** R19.
- **Dependencies:** none.
- **Files:**
  - `Dockerfile`, `compose.yaml`, `Makefile`, `pyproject.toml`, `requirements.in`, `requirements.lock`, `requirements-gen.in`, `requirements-gen.lock`, `.gitignore`, `.dockerignore`
  - `scripts/check_compose.py`, `scripts/facts.py`, `scripts/docker_facts.sh`, `scripts/run_project.sh`, `scripts/lib_teardown.sh`, `scripts/run_exclusive.sh`, `scripts/scratch.sh`, `scripts/controls.sh`, `scripts/evidence.py`
  - `tests/infra/negative/*.yaml`, `tests/infra/test_check_compose.py`, `tests/infra/test_errexit.sh`, `tests/infra/test_control_targets.sh`, `tests/infra/test_teardown.sh`
  - `tests/test_text_hygiene.py`, `tests/test_no_line_splitting.py`
  - `docs/decisions/0001-toolchain-pins.md`, `docs/decisions/0002-infra-provenance.md`
- **Approach:**
  1. Build the images and services per KTD1 and KTD2. The Makefile uses `SHELL := bash` and `.SHELLFLAGS := -euo pipefail -c`, exports `UID` and `GID`, and runs every multi-command step under the errexit wrapper from `CLAUDE.md`.
  2. Adapt the toolkit's infrastructure (KTD3). Set `POLICY` and `COMBINATIONS` to `dev`, `gen` and `oracle`, put `gen` in the no-network set, pin `ORACLE_MOUNTS` to the KTD2 list, and add the identity-baseline and tree-label rules.
  3. Have `run_project.sh` give every CI run a unique project name, an owner token, a flock and an EXIT/INT/TERM teardown.
- **Patterns to follow:** data-contracts-toolkit `compose.yaml`, `Makefile`, `scripts/check_compose.py`, `scripts/run_project.sh` (master 4eb0df4); streaming's container-identity rule (its KTD45).
- **Test scenarios:**
  - Each rendered negative control is rejected for its own reason: `privileged`, `cap_add`, `docker_socket`, `host_network`, `bind_outside_repo`, `repo_mount` (a runtime service mounting the root), `oracle_mounts` (one extra mount), `gen_network` (gen with a network), `swap_not_capped`, `over_budget` (the running total), `unlabelled`, `user_mismatch`, `stale_image_tree`, `container_replaced`.
  - A missing negative control file makes the check fail, not pass.
  - The errexit test proves that a failing step inside a function called from `if` still fails the target.
  - The text-hygiene test fails on a planted U+2028 in a tracked file and passes the allowlisted fixtures.
  - The line-splitting guard fails on a planted `splitlines()` in `src/`.
- **Verification:** on a fresh clone, `make ci` passes `check-compose` against the running `dev`+`oracle` stack and all negative controls, plus the host and infra tests.

### U2. Vendored fixtures and binding

- **Goal:** every input the proof uses is in the repo with recorded provenance, and the binding for the streaming contract is written and checked.
- **Requirements:** R5, R16.
- **Dependencies:** U1.
- **Files:**
  - `scripts/vendor_fixtures.sh`, `fixtures/SOURCES.json`
  - `fixtures/streaming/dbt/**`, `fixtures/streaming/sql/metrics/*.sql`, `fixtures/streaming/ddl/0002_ingest.sql`, `fixtures/contracts/*`, `vendor/data_contracts_toolkit-0.1.0-py3-none-any.whl`
  - `fixtures/streaming/binding.json`
  - `tests/test_fixtures.py`, `tests/test_binding_fixture.py`, `tests/test_toolkit_pin.py`
  - `docs/binding.md`
- **Approach:**
  1. Write the host script per KTD4. It refuses to overwrite a target whose hash differs from `SOURCES.json` unless `--refresh` is given, and prints each source commit it read.
  2. Install the wheel in the `dev` image from `vendor/` by hash.
  3. Write the binding per KTD11.
- **Patterns to follow:** streaming v0.1.1's `requirements-contracts.lock` (wheel by hash); toolkit `docs/integration.md`.
- **Test scenarios:**
  - Every `SOURCES.json` entry's file exists with the recorded SHA-256, and no file under `fixtures/` other than generated or hand-written ones (an explicit allowlist) is missing from `SOURCES.json`.
  - The wheel's SHA-256 equals `9abb3144b0a1e5036a147f633fbfebc5e21d432353ef32811c5da03e2bc102e8`.
  - Every bound column of `binding.json` is a column of `CREATE TABLE ingest.ledger` in the vendored DDL, and every baseline field is bound.
  - Toolkit-loader contract (KTD8): `1.0` loads as a Decimal and `1` as an int; a YAML tag and a duplicate key are refused with the toolkit's codes; `data-contract --version` (or the result's `tool_version`) reports 0.1.0.
  - The vendored compatible and breaking examples run through `data-contract compatibility` against the baseline (with the vendored indicators) and give `compatible` (exit 0) and `incompatible` with `required_added` (exit 1).
- **Verification:** the fixture tests pass in `dev`. `docs/evidence/m1.md` cites the vendoring log, including the source commits.

### U3. Offline manifest generator

- **Goal:** the streaming project's compiled manifest is reproducible from the vendored project without a network.
- **Requirements:** R16, R19.
- **Dependencies:** U1, U2.
- **Files:** `gen/compile_manifest.py`, `gen/normalise_manifest.py`, `gen/profiles.yml`, `fixtures/streaming/manifest.json`, `tests/infra/test_manifest_drift.sh`, `Makefile` (`manifest`, `manifest-check`).
- **Approach:**
  1. Copy the vendored project into the run's output directory.
  2. Compile per KTD5 and normalise per KTD6.
  3. `manifest` installs the result into `fixtures/`. `manifest-check` regenerates into a fresh directory and compares the bytes.
  4. The run records `ip -o link` inside `gen`, showing only `lo`, and an outbound connect that fails.
- **Execution note:** prove the offline route first, before any normalisation work; it decides KTD5.
- **Test scenarios:**
  - `manifest-check` passes on a clean tree and fails when one byte of the committed manifest is changed.
  - It fails when a model file in `fixtures/streaming/dbt/` changes.
  - It fails when normalisation of `generated_at` is removed (control).
  - The committed manifest has `metadata.dbt_schema_version` v12 and `dbt_version` 1.12.5, 19 model nodes, 13 test nodes and no absolute path.
  - The network-isolation record shows only `lo`.
- **Verification:** `manifest-check` passes twice in a row on a fresh clone, and the evidence cites the full log.

### Milestone M2 — Column lineage over the compiled project

### U4. Expected lineage and change cases

- **Goal:** the hand-written truth exists before any engine code.
- **Requirements:** R17, R18; AE1-AE7.
- **Dependencies:** U3.
- **Files:**
  - `tests/expected/lineage.json`, `tests/expected/README.md` (how each entry was read from the SQL)
  - `tests/cases/<case>/new.contract.yaml`, `tests/cases/<case>/case.json`, `tests/cases/<case>/expected-impact.json`
  - `tests/test_expectations_shape.py`, `tests/infra/test_commit_order.sh`
- **Approach:**
  1. Write the lineage for all 19 models, 13 tests and 7 queries in full `build_mode`. `affected` and `affected_group` compile to empty selects and have no dependencies.
  2. Write ten cases, each a one-edit change of the baseline contract unless it reuses a vendored example:
     - `compatible-channel` (AE1) and `breaking-channel` (AE2), the vendored examples;
     - `status-enum-added` (AE3);
     - `property-id-pattern` (AE4);
     - `emitted-at-pattern` (AE5);
     - `star-from-source` (AE6). Its `case.json` declares a planted override: `stg_ledger`'s compiled code becomes `select * from` the ledger source relation, with the expected unresolved code `unexpandable_star`. The end-to-end test applies the override to a copy of the manifest, and the replay reads the same declaration and treats that node as unresolved, with its descendants taken from the `depends_on` entries in `lineage.json`. Every model downstream of `stg_ledger` is then possibly impacted;
     - `amount-minor-money-unit` (AE7);
     - `booking-id-pattern`, which separates fee facts from name matching;
     - `currency-enum-removed`, which separates `mart_booking_daily.currency` from `mart_fee_daily.currency`;
     - `status-rule-extension`, a whole-record `x-status-by-event-type` change (R4).
  3. Commit them in a commit with no `src/` file (KTD18).
- **Execution note:** write each expectation by reading the compiled SQL in `fixtures/streaming/manifest.json`, not the raw Jinja.
- **Test scenarios:**
  - Every manifest model, test and query appears in `lineage.json` exactly once, with no extras.
  - Each case's new contract differs from the baseline only at the paths `case.json` declares (compared structurally after loading).
  - The commit that first adds `tests/expected/lineage.json` precedes the first commit adding `src/contract_impact/lineage.py`.
- **Verification:** the expectations commit exists and the shape tests pass.

### U5. Isolated replay oracle

- **Goal:** an independent recomputation of every case's impact that never sees the analyzer.
- **Requirements:** R17.
- **Dependencies:** U4.
- **Files:** `oracle/replay.py`, `oracle/check.py`, `oracle/manifest.py`, `oracle/README.md`, `tests/infra/test_oracle_isolation.sh`, `Makefile` (`oracle-check`).
- **Approach:**
  1. Write `replay.py` with the standard library only. It reads `binding.json`, `lineage.json` and each `case.json` and applies the KTD14 closure on the expected edges.
  2. `check.py` walks the container's filesystem by content against the image manifest (toolkit pattern) before running the replay, and fails on any `.py` file outside the allowlist.
- **Patterns to follow:** toolkit `oracle/check.py`, `oracle/manifest.py`; streaming learning on content walks.
- **Test scenarios:**
  - The replay reproduces every `expected-impact.json` exactly.
  - Dropping one indirect edge from `lineage.json` makes the replay fail on `status-enum-added` (control).
  - Mounting `src/` into the oracle (a rendered negative) fails the compose check.
  - Copying `src/contract_impact/` under any name into the oracle's view fails the content walk.
- **Verification:** `oracle-check` passes in the isolated service, and both controls fail at their named assertions.

### U6. Manifest reader and node graph

- **Goal:** a safe, narrow reading of the manifest into nodes, relations and a dependency graph.
- **Requirements:** R6, R9, R11; KTD7, KTD13.
- **Dependencies:** U3, U4.
- **Files:** `src/contract_impact/manifest.py`, `tests/test_manifest.py`.
- **Approach:** load per KTD7, index relations per KTD13, and order nodes topologically; a cycle exits 3 with `manifest_cycle`.
- **Test scenarios:**
  - The fixture yields 19 models, 13 tests (8 generic, each attached to its model and column) and the sources `ingest.ledger`, `source.fee_entry`, `source.dimension_revision` and `ops.*`.
  - A v11 schema URL exits 3 with `manifest_version_unsupported`.
  - A duplicate key in the manifest exits 3 with the loader's code, and the message names the input role, not the key.
  - Volatile metadata set to arbitrary values changes nothing that is read.
  - A model with null `compiled_code` is `not_compiled`.
- **Verification:** the manifest tests pass.

### U7. Column lineage engine

- **Goal:** per-node direct and indirect column lineage equal to the hand-written expectations.
- **Requirements:** R6-R9; AE3, AE4, AE6.
- **Dependencies:** U6.
- **Files:** `src/contract_impact/lineage.py`, `docs/supported-sql.md`, `tests/test_lineage.py`, `tests/test_lineage_expected.py`, `scripts/m2_controls.sh`.
- **Approach:** implement KTD12 and the classification table. Walk nodes in topological order so stars expand from resolved upstream outputs, and store per node its output columns, edges and row-level dependencies.
- **Execution note:** test-first against `tests/expected/lineage.json`. When the engine and an expectation disagree, reread the SQL and record which was wrong in the commit message.
- **Test scenarios:**
  - Covers AE3. `mart_booking_daily.bookings` depends on `fct_booking.status` indirectly (WHERE), and `cancelled_bookings` additionally through its FILTER.
  - Covers AE4. `fct_booking.property_region` depends on `stg_ledger.property_id` indirectly; `fct_booking.status` does not depend on it (left-join rule).
  - `fct_booking.*` depends on `booking_version` indirectly (`DISTINCT ON ... ORDER BY`).
  - `published_mart_booking_daily.*` matches its upstream via `m.*`.
  - `fct_booking_fee.property_id` depends on fee entries only, never on the ledger.
  - `fee_decision`'s recursive `running` CTE reaches a fixpoint, and `decision` depends on `fee_minor` directly (through `running.accepted`, a CASE condition).
  - Unresolved nodes publish their names (KTD12): a planted unresolvable node with an explicit projection, upstream of a `this_run()` star reader, leaves the reader resolved.
  - `unresolved_keys` (a top-level `UNION ALL`) resolves, and its `key` column takes `customer_id`, `property_id`, `booking_id` and `reversed_entry_id` from its branches.
  - Covers AE6. A planted node `select * from <ledger relation>` is `unexpandable_star`.
  - Planted nodes are each reported with their code and no message text: a `DO $x$ ... $x$` block (`not_a_query`), an unknown table (`unknown_relation`), an ambiguous unqualified column (`ambiguous_column`), and 10,000 nested parentheses (`parse_error`).
  - The full engine output equals `lineage.json`, compared in both directions.
  - The output is identical under `PYTHONHASHSEED` 0 and 1.
- **Verification:** `tests/test_lineage_expected.py` passes, and the M2 controls fail at their assertions. The controls are:
  - projection-only lineage;
  - a left join treated as inner;
  - `ORDER BY` always indirect;
  - stars left unexpanded;
  - fixpoint off;
  - name matching instead of lineage;
  - unresolved nodes publishing no column names.

### U8. Query files

- **Goal:** the dashboard's metric SQL is part of the lineage.
- **Requirements:** R6, R11, R15; AE3.
- **Dependencies:** U7.
- **Files:** `src/contract_impact/queries.py`, `tests/test_queries.py`.
- **Approach:** read files per KTD17, parse with psycopg placeholders as parameters (supported by sqlglot's postgres dialect), resolve relations per KTD13, and run the same scope walk.
- **Test scenarios:**
  - All 7 metric queries resolve to `published.*` nodes and equal their expectations.
  - `detail.sql`'s `ORDER BY ... LIMIT` makes `booked_at` and `booking_id` indirect.
  - A query reading `public.unknown` is `unknown_relation`.
  - A symlinked `.sql` file, a non-UTF-8 file and a file over 1 MiB are each reported with their codes, without echoing content.
  - A non-`.sql` file is ignored, and the report's notices say how many were ignored.
- **Verification:** the query tests pass, and the full lineage equality includes the queries.

### Milestone M3 — From contract change to impact report

### U9. Change detection and toolkit run

- **Goal:** turn two contracts and a binding into changed fields with source columns, with the toolkit's verdict bound to the same bytes.
- **Requirements:** R1-R5, R15; AE1, AE2, AE5, AE7.
- **Dependencies:** U2, U4.
- **Files:** `src/contract_impact/toolkit_run.py`, `src/contract_impact/changes.py`, `src/contract_impact/binding.py`, `tests/test_toolkit_run.py`, `tests/test_changes.py`, `tests/test_binding.py`.
- **Approach:** implement KTD9 (citing the user-approved Key Decision on R2), KTD10 and KTD11.
- **Test scenarios:**
  - Covers AE1. The compatible example gives `channel` from `definition`, not landed, and the toolkit decision `compatible`.
  - Covers AE2. The breaking example gives `channel` with `required_added` and `definition`/`required` evidence.
  - Covers AE7. A money-unit change gives `amount_minor` from `semantics_changed` only.
  - `maximum: 10` to `maximum: 10.0` is a changed field (typed comparison).
  - A description-only change is not.
  - A changed `$defs/id` pattern marks all four fields that reference it.
  - A root `x-*` change marks every field whole-record.
  - An `additionalProperties` change reaches no column.
  - A result whose `exit_code` disagrees with the subprocess's exit code (planted with a stub CLI) exits 3 with `toolkit_result_mismatch`.
  - A result with `result_version` 2 exits 3 with `toolkit_result_mismatch`.
  - A stub CLI that sleeps past the timeout gives `toolkit_failed`.
  - An invalid envelope exits 3 with `envelope_invalid`.
  - An unbound baseline field is `unbound_field` (unresolved); a binding for a field in neither contract exits 3 with `invalid_binding`.
  - The private copy directory is gone after success and after every error path, and nothing outside it is removed.
- **Verification:** the M3 unit tests pass.

### U10. Impact closure, report and CLI

- **Goal:** the command a reviewer or CI runs, with its report and exit code.
- **Requirements:** R10, R12-R15; AE3, AE6.
- **Dependencies:** U7, U8, U9.
- **Files:** `src/contract_impact/impact.py`, `src/contract_impact/report.py`, `src/contract_impact/cli.py`, `src/contract_impact/__main__.py`, `src/contract_impact/schemas/report.v1.json`, `docs/report-format.md`, `tests/test_impact.py`, `tests/test_report.py`, `tests/test_cli.py`, `tests/test_canary.py`.
- **Approach:** implement KTD14, KTD15 and KTD16. The exit code follows R14, whose labeled Key Decision governs it.
- **User-approved change (2026-12-04, M2 review; see `docs/decisions/0005`):** the report states the fan-out assumption of KTD12
  (a left join repeats a left row once per right-side match; at most one match is assumed). It has an `assumptions` section
  listing, for each impacted node, every left join where the assumption was made (the right alias, `read`, the relations and the
  key columns on both sides, from the lineage's `assumptions`: every left join whose condition is not a row dependency of the
  node, read by projection columns or by nothing), in deterministic order, and the human text carries a standing note
  that fan-out is not modelled. It changes neither the exit code nor `complete`; `docs/report-format.md` and `report.v1.json`
  describe it, and the replay's expected `assumptions` per case are what the end-to-end cases compare.
- **Test scenarios:**
  - The `assumptions` section lists a planted unread left join (`read` false) and a join read only by projection columns (`read` true) with their keys, lists nothing for a join a row clause reads, and leaves the exit code and `complete` unchanged; the human text carries the note.
  - Covers AE3. Exit 1, with `fct_booking.status` direct and its `accepted_values` test reached.
  - Covers AE6. Exit 2, with the planted node and its descendants possibly impacted and `complete` false.
  - Precedence:
    - impact plus an unresolved node on the path gives 2;
    - an unresolved node off the path plus impact gives 1;
    - a bad binding plus anything gives 3.
  - argparse misuse exits 3 with `usage_error`, and a forced exception inside the analysis exits 3 with `internal_error` naming the type only.
  - An `--output` into a read-only directory exits 3 with `output_unwritable` and leaves no partial file.
  - Canary: a marker planted in an enum member, a pattern, a description, a query's SQL literal, a model's compiled SQL and an invalid binding value never appears in stdout, stderr or the JSON, on success and error paths.
  - Human output escapes a planted U+2028 and C1 character in a field name.
  - Every report written validates against `report.v1.json`.
- **Verification:** the CLI tests pass, and `docs/report-format.md` matches the code table (a test compares them).

### U11. End-to-end cases, docs and release

- **Goal:** the ten cases pass through the real CLI against the replay, and the release is reviewed and merged locally.
- **Requirements:** R13, R17, R18; AE1-AE7.
- **Dependencies:** U5, U10.
- **Files:** `tests/test_cases_e2e.py`, `tests/test_determinism.py`, `tests/test_release_checklist.py`, `scripts/m3_controls.sh`, `README.md`, `docs/release-checklist.md`, `docs/evidence/m3.md`.
- **Approach:**
  1. For each case, run the CLI as a subprocess (hard timeout, KTD19) on the baseline and the case's contract.
  2. Assert that the report's impacts equal `expected-impact.json`, its changed fields equal `case.json`, and the exit code equals the case's declared code.
  3. Assert determinism per KTD20.
  4. Pin every release-checklist row's status, with a control in each direction.
- **Test scenarios:**
  - Each of the ten cases passes, and each AE has its named case.
  - Report bytes are identical across hash seeds and time zones.
  - Every raw file `docs/evidence/m3.md` cites is tracked by git.
  - The release-checklist test fails when any row's status is changed.
  - The M3 controls each fail at their assertion:
    - the exit precedence swapped (2 below 1);
    - compatible changes dropped from the changed fields;
    - the left-join rule removed;
    - the toolkit result's exit-code check skipped;
    - `<?N>` paths treated as fields.
- **Verification:** `make ci` passes on a reviewer's fresh clone, the release review passes, and the branch is merged to local master.

---

## Verification Contract

All commands run from the repo root through `make`, which starts containers under a run-scoped project (`scripts/run_project.sh`) after `run_exclusive.sh` preflight. Every result cited in `docs/evidence/` is a committed raw log named with its milestone (`docs/evidence/raw/m<N>/...`), with its exit status written beside it. Evidence quotes counts from the full log, never from console output.

| Gate | Command | Proves | From |
|---|---|---|---|
| Compose and stack rules | `make check-compose` | KTD2 rules on the running stack in total, plus every rendered negative control | M1 |
| Host and infra tests | `make test-host` | errexit wrapper, teardown, control-target uniqueness, commit order (from M2), oracle isolation (from M2) | M1 |
| Unit and integration tests | `make test` (pytest in `dev`) | fixtures, toolkit pin, binding, manifest, lineage, queries, changes, impact, report, CLI, cases | M1 |
| Manifest drift | `make manifest-check` (in `gen`, no network) | committed manifest equals a fresh offline compile, byte for byte | M1 |
| Replay oracle | `make oracle-check` (in `oracle`) | expected impacts equal an independent recomputation | M2 |
| Controls | `make controls M=m1|m2|m3` (scratch clone) | each control fails at its named test and assertion | per milestone |
| Everything | `make ci` | all of the above in order | M1 |

Per-milestone exit checks and evidence:

- **M1** (`docs/evidence/m1.md`):
  - `make ci` passes on a fresh clone at the milestone commit.
  - `manifest-check` passes, with the network-isolation record.
  - Every compose negative control is rejected for its reason.
  - The fixture hashes, wheel hash, binding-versus-DDL and toolkit-pin tests pass.
  - The m1 controls fail at their assertions: a fixture byte changed, normalisation removed, a binding column renamed, a compose rule removed.
  - If the KTD5 fallback was needed, the evidence says so, with the dbt error class.
- **M2** (`docs/evidence/m2.md`):
  - The expectations commit precedes the engine.
  - `oracle-check` passes in isolation.
  - The engine equals the expected lineage for 19 models, 13 tests and 7 queries.
  - Each unresolved-code control is reported with its code.
  - Determinism holds across hash seeds.
  - The m2 controls (U5, U7) fail at their assertions.
  - Any streaming construct recorded as unsupported is listed with its node.
- **M3** (`docs/evidence/m3.md`):
  - All ten cases pass end to end and equal the replay.
  - The exit-code precedence cases pass.
  - The canary passes.
  - Determinism holds across hash seeds and time zones.
  - The m3 controls fail at their assertions.
  - The reviewer's fresh-clone `make ci` passes.
  - The release checklist rows are pinned.

No timing-sensitive or concurrent test is planned. If one appears, it runs 20 times in the evidence before it is called green.

---

## Definition of Done

- Each milestone's exit checks above pass and are recorded in its evidence file, citing committed full logs. Its review findings are fixed, `ce-compound` has run, and `DC/STATUS.md` is updated.
- Every R1-R19 and AE1-AE7 is covered by a named test or evidence row; `docs/release-checklist.md` maps each one.
- Every implementer decision made outside this plan is recorded in this plan's KTDs or in `docs/decisions/` in the same commit.
- No abandoned-attempt code, unused fixture or stray script remains in the diff. Generators and evidence scripts that produced committed files are committed, with drift tests.
- The release repos under `Releases/DC/` are unchanged, apart from read-only `git show` reads.
- The branch is merged to local master with no tag, remote or push. `docker compose down -v` leaves no `jobs.repo=contract-impact-analyzer` container, network or volume.
