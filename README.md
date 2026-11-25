# contract-impact-analyzer

Given a change to a data contract, report which downstream dbt models, columns, tests and dashboard queries it reaches, and
say plainly what the analysis could not resolve.

The released `data-contracts-toolkit` judges whether a contract change is compatible. It cannot tell what the change touches
downstream. This tool runs the toolkit's own compatibility check (a pinned wheel, run as a subprocess; its decision is
repeated unchanged) and then follows column-level lineage through a dbt project's compiled manifest from the fields that
changed. A compatible change can still break a test (a new enum value reaches an `accepted_values` test), and a breaking
change can reach nothing.

## Install and run

Everything runs in Docker; the host needs only Docker, Compose and git. Build the images with `make build` (not `docker
compose build dev`, which labels the image `jobs.tree=unbuilt` and makes the compose check fail until `make build` is run
again). The command is `contract-impact`, installed in the `dev` image; the repository is mounted at `/workspace`, so **every
input must sit inside this repository** (paths are relative to it). Run `export UID GID=$(id -g)` once in your shell first (bash sets `UID` without exporting it), so the containers run as you and
any `--output` file is yours. These commands run as shown; `scripts/check_readme.sh`
(`make readme-check`, part of `make ci`) runs each `$` line below verbatim and compares its exit code with the one written
after `# exit`:

    $ docker compose run --rm dev contract-impact fixtures/contracts/booking-event.baseline.contract.yaml tests/cases/status-enum-added/new.contract.yaml --manifest fixtures/streaming/manifest.json --binding fixtures/streaming/binding.json --queries fixtures/streaming/sql/metrics --indicators fixtures/contracts/quality-indicators.yaml # exit 1
    $ docker compose run --rm dev contract-impact fixtures/contracts/booking-event.baseline.contract.yaml fixtures/contracts/examples/compatible/booking-event.contract.yaml --manifest fixtures/streaming/manifest.json --binding fixtures/streaming/binding.json --indicators fixtures/contracts/quality-indicators.yaml --format json # exit 0

The first is a new `status` value: the toolkit says compatible, yet the change reaches a fact table, a mart, an
`accepted_values` test and five dashboard queries (exit 1). The second adds an optional `channel` that no model reads
(exit 0). Options: `--manifest M` and `--binding B` (required), `--queries DIR`, `--indicators F`, `--format human|json`
(default human) and `--output FILE` (written atomically).

Inputs: the old and new contract envelopes (toolkit format), a compiled dbt manifest (schema v12), a binding file
(`docs/binding.md`), optionally a directory of `.sql` query files (psycopg named parameters accepted) and the indicator
manifest the toolkit needs for contracts that list quality indicators. No network access is used. `make ci` runs the whole
local pipeline (compose check, tests, oracle check, manifest drift check, README commands); `make controls M=m3` runs the
mutation controls. The dev image installs the vendored toolkit wheel by hash (`requirements.lock`) and sqlglot 30.37.0; the
runtime has no dbt. Only the manifest generator (`make manifest`) uses it.

## Using it in CI

The exit code reports **downstream reach only**. A change the toolkit calls incompatible that reaches nothing downstream
exits 0 (the toolkit, not this tool, judges compatibility), so a CI step that gates only on this exit code lets a breaking
change through. Gate compatibility separately: run the toolkit's own check, or fail on the toolkit's verdict in this report.
The human text prints a `WARNING` line right after its headline whenever the decision is not `compatible`, and the JSON
carries `toolkit.compatible`. This one-liner fails (exit 1) unless the toolkit says compatible:

    $ docker compose run --rm dev sh -c "contract-impact fixtures/contracts/booking-event.baseline.contract.yaml fixtures/contracts/examples/breaking/booking-event.contract.yaml --manifest fixtures/streaming/manifest.json --binding fixtures/streaming/binding.json --indicators fixtures/contracts/quality-indicators.yaml --format json | python -c 'import json,sys; sys.exit(not json.load(sys.stdin)[\"toolkit\"][\"compatible\"])'" # exit 1

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | complete, and nothing downstream is reached |
| 1 | complete, and something downstream is reached |
| 2 | incomplete: something on the impacted path could not be resolved |
| 3 | an input, configuration or run error |

The worst wins (3, 2, 1, 0). Python's own exit codes never escape. The toolkit's verdict does not change the exit code. The
report (`docs/report-format.md`) holds the toolkit's decision and finding codes, the compile configuration analysed, the
changed fields, every reached node and column with the fields that reach it (direct or indirect), possibly impacted nodes,
unresolved items with reasons, the assumptions, and the SHA-256 of every input. The same inputs give the same bytes.

## Limits you should know

- **Fan-out is assumed away.** A left join repeats a left row once per right-side match. The analysis assumes at most one
  match, so a change that only multiplies rows through a join is not reported as reaching it. Every such left join of an
  impacted node is listed under `assumptions` (with whether a column reads its right side), in JSON and in the text, and the
  assumption never changes an exit code.
- **One compile configuration.** Lineage is of the configuration the manifest was compiled in (`full`), stated in every
  report. The `incremental` and `backfill` modes need a live database and are not analysed.
- **A supported SQL subset.** Anything outside it (`docs/supported-sql.md`) makes that node unresolved with a reason code. An
  unresolved node on the impacted path, an old field with no binding, a binding to a source the manifest lacks, and a query
  that cannot be read are reported as possibly impacted and make the result incomplete (exit 2), never as "no impact".
- **Never-read nodes can make a report incomplete.** A seed, snapshot, analysis, hook or ephemeral model is not read (its SQL is
  not analysed); one downstream of a reached model is reported as possibly impacted (exit 2) even when nothing reads it, and
  every seed is listed under `unresolved` as `unsupported_node` (off the path, no effect on the exit code).
- **Lineage is static.** It reads compiled SQL; it does not run it, and it cannot see what the database does with data (an
  execution oracle was declined for this release).
- **The binding is explicit and yours.** Name matching is wrong across sources in the streaming project, so you say which
  columns hold each field. The tool checks it for completeness, not for truth.
- **The toolkit's version is pinned** (wheel in `vendor/`, hash in `requirements.lock`); a newer toolkit means a new pin.

## Layout

`src/contract_impact/` the package (`cli.py`, `toolkit_run.py`, `changes.py`, `binding.py`, `lineage.py`, `manifest.py`,
`queries.py`, `impact.py`, `report.py`, `schemas/report.v1.json`); `fixtures/` the vendored streaming project, contracts and
manifest with their recorded origins; `oracle/` the independent stdlib replay; `tests/cases/` the ten planted changes with
hand-written expected impact; `docs/` format, binding, supported SQL, decisions, release checklist, evidence. See
`docs/release-checklist.md` for every requirement mapped to the test and the evidence that prove it.
