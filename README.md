# contract-impact-analyzer

Given a change to a data contract, report which downstream dbt models, columns, tests and dashboard queries it reaches, and
say plainly what the analysis could not resolve.

The released `data-contracts-toolkit` judges whether a contract change is compatible. It cannot tell what the change touches
downstream. This tool runs the toolkit's own compatibility check (a pinned wheel, run as a subprocess; its decision is
repeated unchanged) and then follows column-level lineage through a dbt project's compiled manifest from the fields that
changed. A compatible change can still break a test (a new enum value reaches an `accepted_values` test), and a breaking
change can reach nothing.

## Install and run

Everything runs in Docker; the host needs only Docker and git.

    docker compose build dev
    docker compose run --rm dev contract-impact OLD.contract.yaml NEW.contract.yaml \
        --manifest manifest.json --binding binding.json \
        [--queries DIR] [--indicators indicators.yaml] [--format human|json] [--output FILE]

`make ci` runs the whole local pipeline (compose check, tests, oracle check, manifest drift check). `make controls M=m3`
runs the mutation controls. The dev image installs the vendored toolkit wheel by hash (`requirements.lock`) and sqlglot
30.37.0; the runtime has no dbt. Only the manifest generator (`make manifest`) uses it.

Inputs: the old and new contract envelopes (toolkit format), a compiled dbt manifest (schema v12), a binding file
(`docs/binding.md`), optionally a directory of `.sql` query files (psycopg named parameters accepted) and the indicator
manifest the toolkit needs for contracts that list quality indicators. No network access is used.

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
