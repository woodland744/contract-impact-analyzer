---
title: A forced add of an evidence directory tracked 484 scratch files, so guard what is tracked, not only what is cited
date: 2026-12-04
category: workflow-issues
module: docs/evidence/raw, tests/infra/test_tracked_files.sh
problem_type: workflow_issue
component: development_workflow
severity: medium
symptoms:
  - "484 scratch files under the git-ignored docs/evidence/raw/ were tracked (run lock, nine facts-* directories, controls scratch runs, loose logs); 139 of them held the workstation path"
  - "Four __pycache__ .pyc files were tracked and made a fresh clone's tree dirty after its first run, which the compose check rejects (dirty_tree)"
  - "Every evidence and tracked-citation test passed, because each checks that cited files are tracked, never that nothing else is"
applies_when:
  - Evidence or generated files live in a git-ignored directory and must be force-added to be committed
  - Several agents share a working tree and stage with explicit paths
  - Tests check that cited files are tracked (git ls-files --error-unmatch) but not the reverse
tags: [git, force-add, evidence, gitignore, tracked-files, hygiene, workspace-rule]
---

# A forced add of an evidence directory tracked 484 scratch files, so guard what is tracked, not only what is cited

## Context

The workspace rule says every raw file that evidence cites is committed, force-added from ignored directories, and a test checks each cited file with `git ls-files --error-unmatch`. Commit `04b784a` (the M2 closure) followed the rule for its list of files. But it force-added the evidence directory as a whole (decision 0009 reconstructs it as `git add -f -- docs/evidence/...`), which swept in everything under `docs/evidence/raw/`:

- a run lock;
- nine `facts-*` directories;
- three `m1-controls-*` and two `m2-controls-*` scratch runs;
- loose logs.

That is 484 files, none cited by any evidence document, test, script or Makefile target, and 139 of them carried the workstation path. The same commit also tracked four `__pycache__` `.pyc` files under `src/` (488 files in all); how those were staged is not recorded.

The citation tests could not see this: they prove cited files are tracked, and are silent about tracked files nobody cites. The four bytecode files were noticed first, because they dirtied fresh clones, and were untracked in `f1445d1` (decision 0006, item 12) without the cause being found. The 484 were found only in release review round 5, the third release check (fixed in `f7ea32f`, recorded in `docs/decisions/0009-tracked-files-guard.md`).

## Guidance

- **Never force-add a directory.** `git add -f` overrides `.gitignore` for everything under the path, which is exactly the protection the ignore file exists to give. Force-add the specific evidence files, or one milestone directory whose contents are all cited: here, `git add -f -- docs/evidence/raw/m<N>/`. Check `git diff --cached --stat` before committing.
- **Add a guard on what is tracked.** `tests/infra/test_tracked_files.sh` (part of `make test-host`, so of `make ci`) fails when either of these holds:
  - a tracked file under `docs/evidence/raw/` is outside `raw/m<N>/`;
  - anywhere in the tree, a bytecode file, `__pycache__`, `.pytest_cache`, run-owner marker, scratch directory, run lock, facts directory, build output or egg-info is tracked.

  It has controls in synthetic repositories in both directions: a clean tree passes, and each kind of stray file fails with its path named.
- **When a stray tracked file is found, find how it got in** before untracking it. A file under an ignored path can only enter through a forced add, so the fix belongs to the staging habit, not to the file.
- **Untrack without rewriting history** (`git rm -r --cached`). The files stay on disk, ignored, and the cited evidence stays tracked.

## Why This Matters

The force-add rule exists so that evidence survives in history. Its cost is that it switches off the one mechanism, `.gitignore`, that keeps scratch output, workstation paths and bytecode out of commits. A citation check is one-sided: it proves nothing is missing, never that nothing extra arrived. A two-sided tree guard makes the force-add rule safe to follow.

## When to Apply

- Any repo that commits evidence or generated artifacts from ignored directories.
- Shared working trees where several agents stage files, since a swept-in file may belong to someone else's run.

## Examples

Before: a forced add of the whole evidence directory (inferred from decision 0009; meant to stage the M2 closure's logs) tracked 484 files.

After: `git add -f -- docs/evidence/raw/m3/` plus `make test-host`. The tracked-files guard fails, naming the path, if anything outside `raw/m<N>/` or any stray kind is tracked.

## Related

- The workspace `CLAUDE.md` rules "Stage explicit paths only" and "Every raw file evidence cites is committed (force-add from ignored dirs)", which this incident shows need each other.
- data-contracts-toolkit `docs/solutions/workflow-issues/evidence-cited-from-a-git-ignored-directory-cannot-be-confirmed-from-history.md`: why cited evidence must be force-added, the other half of this rule.
