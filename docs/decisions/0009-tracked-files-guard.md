# Nothing stray is tracked

`04b784a` (the M2 P3 closure) tracked 484 scratch files under `docs/evidence/raw/` (a run lock, nine `facts-*` directories, three
`m1-controls-*` and two `m2-controls-*` scratch runs, loose logs; 139 of them carry the workstation path) and four `__pycache__`
`.pyc` files, none of it cited by any evidence document, test, script or Makefile target (checked by name and directory before
untracking; the only hit, `.run_exclusive.lock`, is the lock path `scripts/run_exclusive.sh` creates, not a reference to the
tracked file).

**Cause.** `docs/evidence/raw/` and `__pycache__/` are git-ignored, so the files can only have been staged by a forced add of a
whole directory (`git add -f -- docs/evidence/...` meant to stage the evidence files of the closure); an explicit list of files
would not have swept them in. The workspace rule (stage explicit paths) was followed for the file list but not for that
directory.

**Fix.** The 484 paths were untracked with `git rm -r --cached` (files stay on disk, ignored; history is not rewritten). The cited
evidence under `docs/evidence/raw/m1/`, `m2/` and `m3/` stays tracked and force-addable as before.

**Guard.** `tests/infra/test_tracked_files.sh` (part of `make test-host`, so of `make ci`) fails when any tracked file under
`docs/evidence/raw/` is outside `raw/m<N>/`, or anywhere in the tree a bytecode file, `__pycache__`, `.pytest_cache`, run-owner
marker, scratch directory, run lock, facts directory, build output or egg-info is tracked. It has controls in synthetic
repositories in both directions: a clean tree passes and each kind of stray file fails with its path named. Staging stays
explicit-path: a directory is never force-added; evidence files are added by `git add -f -- <the m<N> directory>` only.
