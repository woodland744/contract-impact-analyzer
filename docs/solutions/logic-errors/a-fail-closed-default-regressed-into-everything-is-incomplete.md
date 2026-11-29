---
title: A fail-closed default regressed into "every report is incomplete" because only its on-path case was tested
date: 2026-12-04
category: logic-errors
module: impact path (src/contract_impact/impact.py dependencies), lineage read sets (src/contract_impact/lineage.py)
problem_type: logic_error
component: service_layer
symptoms:
  - "After a release fix (06de3ca), marking one off-path model as ephemeral turned an ordinary status change from exit 1 (complete) into exit 2 (incomplete) in the release review probe"
  - "The same happened for a node with compiled_code null"
  - "A manifest with one seed shaped as dbt 1.12 writes it (depends_on has macros only) stopped the analysis with exit 3"
root_cause: logic_error
resolution_type: code_fix
severity: high
tags: [fail-closed, conservative-default, completeness, dbt-manifest, ephemeral, seed, off-path-test]
---

# A fail-closed default regressed into "every report is incomplete" because only its on-path case was tested

## Problem

The release review asked that an unresolved model reading a relation outside its `depends_on` be put on the impacted path. The fix (`06de3ca`) made a node whose relations are unknown (`relations is None`) "read anything", so it sits on the path of every landed change. That is the right rule for SQL that cannot be parsed. But the lineage step also gave `relations=None` to every node whose SQL is never read by design: seeds, snapshots, analyses, hooks, ephemeral models and uncompiled nodes. One ephemeral model anywhere in a project then made every report exit 2.

## Symptoms

- The release reviewer's probe: plant `materialized: ephemeral` on the off-path `fee_rejection` and change `status`. The result was exit 2, incomplete, with 2 nodes possibly impacted. Before the fix it was exit 1 and complete, because its `depends_on` (`fee_decision`) is not reached. The committed regression cell uses an off-path leaf instead (`ephemeral-off-the-path` in `tests/test_path_matrix.py`).
- `compiled_code: null` on the same node gives the same result.
- A seed shaped as dbt 1.12 writes it (`depends_on: {"macros": []}`, no `nodes` key) made the manifest reader exit 3 with `manifest_malformed`. The reader had required `depends_on.nodes` since M2, and the report schema rejected `seed:`/`snapshot:` keys.

## What Didn't Work

- **"Unknown means anything" for every node without visible relations.** It is safe on the path and wrong off it. One rule covered two different cases: SQL the tool tried and failed to read, and SQL it never reads. The fix's tests only covered the case that motivated it, an unresolved model that should be on the path.
- **Treating a seed as an unknown relation.** It would have made every project with a seed exit 2 on every change, the same regression by another route.

## Solution

Decision `docs/decisions/0008-which-relations-a-node-reads.md` separates the two cases:

- **SQL that could not be parsed reads anything** (rule 4). It has no trustworthy read set.
- **SQL that is never read by design reads what the manifest says** (rule 5). Its read set is the manifest's `depends_on`, which dbt computed and which is bounded. The node is on the path only if that `depends_on` reaches a changed or reached relation.
- **Seeds and snapshots resolve as leaf relations**, like sources. A missing `depends_on.nodes` means none, and report keys are `<resource_type>:<name>`.

In code, `dependencies` in `src/contract_impact/impact.py` keeps `depends_on` for lineage results whose code is in `NEVER_READ`, and sets reads to `None` only when relations are genuinely unknown.

`tests/test_path_matrix.py` then pins both directions for each node kind:

- `test_a_node_cell[ephemeral-off-the-path]` must stay complete;
- the on-path cells must be possibly impacted;
- `test_a_change_that_lands_nowhere_puts_no_node_on_any_path` checks that a change landing nowhere puts no node on any path.

The m3 controls `never-read-sql-reads-anything` and `seed-is-an-unknown-relation` restore each wrong rule and fail at the `ephemeral-off-the-path` cell and at `test_a_model_that_reads_a_seed_resolves_and_is_off_the_path` respectively.

## Why This Works

"Fail closed" is only free when the closed outcome is rare. Here the closed outcome (exit 2) is what a CI job sees on every run, so a conservative rule that fires on ordinary projects is a usability failure that trains people to ignore exit 2. The distinction that keeps it honest: be maximally conservative where the tool has no information, and use the information dbt already has where the tool merely chose not to look.

## Prevention

- **Every conservative rule gets an off-path test as well as an on-path one.** An ordinary input that the rule should not touch must stay complete, at the same exit code as before.
- **Before shipping a fail-closed change, run it on a realistic project shape**, including seeds, snapshots and ephemeral models even when the fixture has none. The vendored project had none of them, which is how both the crash and the regression escaped.
- **Name the distinct cases a "we don't know" value can mean** (failed to read, never read, read but unknown name) and give each its own rule. A single `None` meant three things here.
- Known limits stated rather than hidden (decision 0008): an analysis or hook downstream of a reached model is still possibly impacted, and every seed is listed under `unresolved` off the path. Narrowing these is a v0.1.1 candidate.

## Related

- `docs/solutions/design-patterns/a-structural-completeness-guard-converges-where-case-by-case-fixes-do-not.md`: the guard is also fail-closed; its exemptions have controls for the same reason.
- `docs/decisions/0007-m3-review-round-2.md` (item 2) introduced the rule; `docs/decisions/0008-which-relations-a-node-reads.md` replaced it.
