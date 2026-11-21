# M3 review round 2 (release review of 1aba0e6)

1. **The documented command runs (P1-1).** The dev image sets `PYTHONPATH=/workspace/src` and installs a two-line
   `/usr/local/bin/contract-impact` shim (`exec python -m contract_impact "$@"`) instead of installing the package: the
   repository is always mounted at `/workspace`, so the image stays reproducible and the code under test is the code run.
   The README says every input must sit inside the repository. `scripts/check_readme.sh` (`make readme-check`, part of
   `make ci`) runs each `$ COMMAND # exit N` line of the README verbatim and compares exit codes; it has host controls
   (`tests/infra/test_check_readme.sh`) and two mutation controls in `scripts/m3_controls.sh`. The Python tests keep
   `PYTHONPATH=<repo>/src` for their CLI subprocess on purpose: the mutation controls run them in a scratch clone, and
   the image's own path points at the shared tree, so the override is what makes a control mutate the code that runs.
2. **A node's reads are its SQL's relations as well as `depends_on` (P2-1).** `impact.dependencies` unions the manifest's
   `depends_on` with the relations the lineage walk found for models and tests (a hard-coded relation is not a `ref`). A node
   whose relations cannot be known (`relations` is `None`) reads anything: it is on the path of every landed change.
   To make that precise, `lineage.read_relations` now returns the relations that do resolve even when another does not
   (the node is still `unknown_relation`), so an unknown relation does not hide a known one. No vendored expectation
   changed: all 19 models, 5 singular tests and 7 queries resolve, and the full suite including the lineage equality and the
   ten cases passed unchanged; one test that pinned `relations is None` for an unknown relation now pins the new value.
3. **Contract parse errors name the input (P3-1).** The two contracts are parsed with the toolkit loader before the toolkit
   runs, so a non-UTF-8, duplicate-key or over-deep contract is `old` or `new` with the loader's code
   (`invalid_utf8`, `duplicate_key`, `too_deep`), as `docs/report-format.md` says.
4. **A toolkit decision that is not compatible is flagged without a new exit code (P3-2).** The human text prints
   `WARNING: the toolkit says <decision> (exit N); this exit code reports downstream reach only, so gate compatibility
   separately.` directly after the headline, the JSON `toolkit` carries `compatible` (true only for `compatible`), and the
   README has a "Using it in CI" section with a one-liner that is run by the README check. `impact_version` stays 1: the
   field is additive, required by the schema, and no report of the unreleased 0.1.0 exists outside the repository.
5. **`CIA_RELEASES` is required (P3-5)** by `scripts/vendor_fixtures.sh`; no tracked file outside raw evidence logs
   holds a workstation path or user name (checked with `git grep`).
6. **The report-format code table is derived from the engine's constants** in `tests/test_report_format.py`, which
   exposed two codes missing from the table (`unknown_column`, `unsupported_construct`); they are documented now.
7. **`docs/supported-sql.md`** lists the conservative rejections (`IN (VALUES ...)`, `::regclass`, `(b).field`).
