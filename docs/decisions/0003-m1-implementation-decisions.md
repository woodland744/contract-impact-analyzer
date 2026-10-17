# 0003: Decisions made while implementing M1

Non-product decisions the implementer took inside the plan's KTDs (workspace rule: decisions live in
the repo). Product questions: none arose.

## KTD5 outcome: the offline compile works, no fallback

`dbt --no-version-check --no-populate-cache compile --no-introspect --vars '{run_id: impact_fixture}'`
exits 0 in a `network_mode: none` container with no database: dbt 1.12.5 with dbt-postgres 1.11.0
found 19 models, 13 data tests and 8 sources, compiled all 32 nodes, and wrote `manifest.json` and
`run_results.json` (32 `success`). Its log shows only `Acquiring new postgres connection 'master'` and
`Connection 'master' was properly closed`: the connection object is created lazily and never opened.
So the `pg-gen` fallback and the internal-network amendment are not needed, and `gen` keeps
`network_mode: none`. `--no-version-check` was added so dbt does not try to reach the package index
(it only printed a warning without it). The run records the container's interfaces
(`/sys/class/net`: only `lo`) and a failing outbound connect (`ENETUNREACH`) in `isolation.json`; the
image has no `ip` command, so the plan's `ip -o link` is replaced by the same facts read from `/sys`.

## Manifest generation details

- dbt runs with its default relative target path inside a copy of the project, so `compiled_path` is
  relative. With an absolute `--target-path` the container path leaked into 32 `compiled_path`
  strings and KTD6 step 2 (fail, never rewrite) would have fired.
- The committed manifest is written compact (`separators=(",", ":")`), sorted, ASCII, one final
  newline (KTD6 step 3 leaves the layout open). It is 660 KB; 548 KB of dbt's own macros stay in it,
  because the file is dbt's output with only the volatile fields fixed.
- The generator's output directory is `build/gen-out/run.XXXXXX`, made by `mktemp` on the host and
  removed by the host script after the run; the container refuses a directory that is not empty.
  `compose.yaml` mounts `build/gen-out` (git-ignored, created by the script as the host user, never by
  Docker).

## Stack and compose check

- KTD2 asks for the check to run "against the running dev+oracle stack". `scripts/stack.sh up` starts
  both as idle `docker compose run -d` one-offs of the run project (so their definitions, limits and
  mounts are exactly the compose file's) and records `service id StartedAt RestartCount` in
  `docs/evidence/raw/.stack-baseline-<project>`. `scripts/check_stack.sh` collects the facts while they
  run, runs the checker inside the running dev container, and removes the stack whatever happened.
  `stack.sh` refuses any project that is not a run project.
- `run_exclusive.sh` no longer counts a dev container of the caller's own project as "another
  runner"; a dev container of any other project still refuses (tested both ways).
- The checker requires exactly one running `dev` and one `oracle` of the project (`stack_not_running`),
  so a facts directory with no stack fails instead of passing vacuously. `gen` is judged only while
  it runs.
- The negative controls that compose alone cannot render (`container_replaced`, `stack_not_running`,
  `stale_image_tree`) are the stack's real facts with one change, and count only when the real facts
  do not already show that reason.
- `scripts/build_images.sh` stamps `jobs.tree` from HEAD's tree and refuses a dirty tree; `make ci`
  builds first. `make build` is therefore strict; day-to-day test runs do not rebuild the images
  because the images hold only the toolchain, not the code.

## Oracle in M1

The oracle service exists in M1 (the compose rules pin its four mounts), so `oracle/check.py` and
`oracle/manifest.py` are adapted now: the content walk, the allowlist of data under `/oracle`, the
forbidden package names and the mount table. The differential of the toolkit's oracle is not
carried over; the replay and `oracle-check` belong to M2. `tests/expected/README.md` and
`tests/cases/README.md` exist only so the bind-mount sources exist as host-user directories (a missing
source would be created by Docker as root). M2 adds `lineage.json` and the cases beside them.
`tests/infra/test_oracle_isolation.sh` (the container cases that put analyzer code into the oracle)
is not adapted: there is no analyzer code yet. It is part of M2 (U5).

## Other

- No locale proof: the dev image installs no extra locales, `evidence.py` has no locale checks, and
  its header records the time zone (UTC), the toolchain pins, the toolkit wheel hash and each image's
  `jobs.tree`. The plan cuts a locale proof; KTD20's `Asia/Kolkata` time zone works in the image
  (checked with `zoneinfo`).
- The toolkit version is read from the result's `tool_version`: `data-contract --version` is not an
  option (it exits 3 with `usage_error`).
- Mutation controls that need a test which clones HEAD itself (`test_manifest_drift.sh`) use
  `committed_control` in `scripts/controls.sh`: the mutation is committed in the scratch clone, the
  test runs, and the clone is reset to the saved HEAD and verified.
- `docs/evidence/raw/` is git-ignored as in the toolkit; every raw file the evidence cites is added
  with `git add -f` and checked by a test in the milestone that writes evidence.
