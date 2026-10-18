# 0004: Decisions of the M1 fix round (review of f09bce5)

Non-product decisions taken while fixing the review's findings. Nothing here changes a product requirement.

## P2 findings

- **P2-1, judge the containers that do the work.** `scripts/check_stack.sh` now takes an optional
  command. `make ci` runs pytest through it with `docker exec` inside the running dev container, between
  a first check (identity baseline, limits, tree label, no work yet) and a second check on freshly collected
  facts (`facts-<stamp>-stack-after`): a restart, an OOM kill or a memory limit hit during the tests shows
  there, and the evidence header reads the after-facts. The manifest compiles in `gen`, a one-shot that
  cannot be checked from outside after it exits, so `gen/compile_manifest.py` reads its own
  `/sys/fs/cgroup/memory.events` after dbt finished, writes `cgroup.json`, and fails unless `max`, `oom`
  and `oom_kill` are 0 (a missing counter fails too). `tests/infra/test_check_stack.sh` pins the sequence
  (work between two checks, failing check or work fails the script, the stack is removed every time) with
  stubs; the controls strip the second check and neutralise the counter test.
  Not covered: the containers of `make controls` and of the host tests (scratch clones, one-offs) are
  still judged only by their run project's budget preflight and teardown, not by memory.events.
- **P2-2, build_mode is asserted from compiled SQL.** `affected_group` must end in `where false` (empty in
  full mode) and `mart_booking_daily` must depend on exactly `fct_booking`; the control edits the committed
  manifest so the first fails.
- **P2-3, evidence is pinned.** `tests/infra/test_evidence_files.sh` (host, uses `git ls-files
  --error-unmatch`) checks every backticked `m1-*` / `r2-*` name in `docs/evidence/m1.md`, with controls
  for a missing file, an untracked file and an empty parse. `tests/test_evidence_m1.py` pins each table
  row's status; its own tests flip a row in each direction, add and remove a row.
- **P2-4, timing-sensitive tests run 20 times.** `make repeat` (`scripts/repeat_tests.sh`) runs
  `test_scratch.sh`, `test_run_exclusive.sh` and `test_run_project.sh` 20 times each and logs every run's
  status and duration. `test_scratch.sh` now waits for the marker file (and asserts the lock is held at that
  moment) instead of `sleep 3`, so the marked-but-locked case cannot be skipped.

## P3 findings

- **P3-1 fixed:** the `gen-network-allowed` control targets the gen_network cases of
  `test_violation_fails_with_its_reason`, which assert the reason.
- **P3-2 fixed, with one limit kept.** The whole of `test-host` runs under one `run_exclusive` preflight
  (`scripts/run_host_tests.sh`, `--starts "oracle gen"`), `controls` budgets `dev` and `gen`, and the
  other-runner probe refuses a running `dev` or `gen` container of another project. The probe does not
  include `oracle`: `test_run_project.sh` deliberately holds oracle one-offs of two projects at once. The
  lock file stays per checkout (a fresh clone has its own), so two runners are separated by the probe
  and the budget, which leaves a short race between probe and start; the DC runner slot assigned by the
  orchestrator is what rules that out.
- **P3-3 fixed:** `gen/normalise_manifest.py` zeroes `created_at` only on entries of top-level collections
  and fails on any other `created_at` (for example a column of that name).
- **P3-4 fixed:** dbt runs with `--no-use-colors`; `tests/test_text_hygiene.py` now scans the committed
  evidence under `docs/evidence/raw/m1/` and keeps skipping the git-ignored scratch beside it. The nine
  round-1 logs hold dbt's U+001B colour codes and stay as recorded; they are allowlisted by name.
- **P3-5 fixed:** `check_compose.py` fails `dirty_tree` (with a fact-level negative control) and
  `evidence.py header` refuses a dirty tree. `make check-compose` and `make ci` therefore need a committed
  tree; `make test` does not.
- **P3-6 fixed:** the substitutions in `gen_manifest.sh`, `docker_facts.sh` and `run_exclusive.sh` are
  assigned to variables first.
- **P3-7 fixed:** `make oracle-check` exists and runs `oracle/check.py` in the oracle container as part
  of `make ci`, so that code is executed in M1 (the container cases that put analyzer code into the oracle
  stay with M2). `pyproject.toml` keeps `contract_impact.cli:main` because KTD21 puts the console script
  in the package metadata now; the module arrives in M3.
