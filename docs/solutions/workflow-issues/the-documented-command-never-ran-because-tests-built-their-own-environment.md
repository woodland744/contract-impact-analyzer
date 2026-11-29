---
title: The documented command never ran, because every test built its own environment
date: 2026-12-04
category: workflow-issues
module: README, Dockerfile dev target, scripts/check_readme.sh
problem_type: workflow_issue
component: development_workflow
severity: high
symptoms:
  - "The README's `docker compose run --rm dev contract-impact ...` exited 127 (tini: exec contract-impact failed: No such file or directory)"
  - "`python -m contract_impact` in the same container exited 1 (No module named contract_impact)"
  - "All 598 tests, the controls and the M1-M3 evidence were green at the time (release review of 1aba0e6)"
applies_when:
  - A tool's documented entry point is a command a user types, but the tests call the code through their own harness
  - Tests set PYTHONPATH, install paths or environment variables themselves
  - A release's acceptance relies on test evidence rather than on running the documented steps
tags: [readme, entry-point, pythonpath, release-review, documentation-drift, ci]
---

# The documented command never ran, because every test built its own environment

## Context

M3 shipped the CLI (`contract-impact`, plan KTD16) with a README showing `docker compose run --rm dev contract-impact ...`. All tests passed, including end-to-end tests that ran the CLI as a subprocess with a hard timeout for every case. The release review ran the README's command as written and reported exit 127 (finding P1-1; its output text is in the review, not in this repo). The dev image installed only the dependency lock (no package, no console script), and nothing set `PYTHONPATH`. The tests never noticed, because `tests/helpers.py` builds the subprocess environment itself, including `PYTHONPATH=<repo>/src`. They proved the code worked, not that a user could reach it.

## Guidance

- **Run the documented commands verbatim in CI.** `scripts/check_readme.sh` (`make readme-check`, part of `make ci`) runs every `$ COMMAND # exit N` line of the README as written and compares exit codes. A shown command without a documented exit code fails, and so does a README with none.
  - Host controls in `tests/infra/test_check_readme.sh` cover a wrong exit code and an unrunnable command.
  - m3 controls (`readme-exit-code-differs`, `readme-command-cannot-run`) mutate the README in a scratch clone and must fail.
- **Give the entry point a test of its own, separate from tests that need a controlled environment.** Tests may legitimately set `PYTHONPATH`. Here they must: mutation controls run in a scratch clone, and the image's path points at the shared tree. But then those tests cannot also stand as evidence for the documented path.
- **Make the image serve the documented path.** The dev image sets `ENV PYTHONPATH=/workspace/src` and installs a two-line `/usr/local/bin/contract-impact` shim (`exec python -m contract_impact "$@"`), recorded in `docs/decisions/0007-m3-review-round-2.md` (item 1).
- **Put the README's CI recipe under the same check.** The "Using it in CI" one-liner is also a `$ ... # exit N` line, so it cannot drift either.

## Why This Matters

The README is the product's interface for every first-time user and every CI job that copies it. Test suites routinely build the environment they need, which is exactly what hides a broken entry point. The defect was P1 and invisible to 598 passing tests. It surfaced only because the reviewer typed the documented command.

## When to Apply

- Every project with a README that shows commands, and especially a CLI release.
- Whenever test helpers set environment variables, install paths or working directories that the documented commands do not.

## Examples

A README line checked by `make readme-check` (the compatible v0.1.1 example; it is indented in the README's code block):

```text
$ docker compose run --rm dev contract-impact fixtures/contracts/booking-event.baseline.contract.yaml fixtures/contracts/examples/compatible/booking-event.contract.yaml --manifest fixtures/streaming/manifest.json --binding fixtures/streaming/binding.json --indicators fixtures/contracts/quality-indicators.yaml --format json # exit 0
```

The check fails if the command cannot run (exit 127 is not 0) or if its exit code drifts from the documented one.
