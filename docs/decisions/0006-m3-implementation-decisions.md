# M3 implementation decisions

Decisions made while implementing M3 (U9 to U11) that the plan does not state. Product questions are not decided here.

1. **Toolkit decision `invalid`.** The toolkit reports a contract it rejects as decision `invalid` with process exit 1 (not
   `error`/3, as the plan assumed from its format document). The analyzer maps `invalid` to `envelope_invalid` (role
   `contracts`, exit 3) and keeps `error` for `toolkit_error`. The result's `exit_code` must equal the decision's mapped
   code (`compatible` 0, `incompatible` 1, `review_required` 2, `invalid` 1, `error` 3) and the process's.
2. **Quality indicators are the toolkit's.** A contract that lists indicators without `--indicators` is a toolkit error
   (exit 3 `toolkit_error`), not an invalid envelope.
3. **Findings name a field only when a contract declares it.** `/owner` and `/retention` are metadata paths, not fields;
   `/semantics/<f>` and `/classifications/<f>` name `<f>` through their last pointer segment.
4. **Toolkit environment.** The subprocess gets `PATH`, `LANG`, `TZ` only, runs `python -I`, with stdin closed, a 60 s
   timeout and a private mkdtemp directory removed on every path. Its stdout, stderr and error text are never read into a
   report.
5. **Unresolved on-path rule (impact.py).** A node is possibly impacted when it is unresolved and reads a reached relation
   or the bound source, or when it reads a possibly impacted node. A query whose relations cannot be told is on the path
   whenever any changed field lands (a landed field reaches a bound column, and the query could read it).
6. **Input hashes** are SHA-256 of the bytes read: the private copies of the contracts and indicators, the manifest and the
   binding file, and for the queries directory one hash over the sorted names and file hashes (or the unreadable code).
7. **Report notices** are three fixed statements (toolkit decision unchanged, compile configuration only, fan-out
   assumption) plus a count of ignored directory entries when there are any.
8. **Test layout.** `tests/helpers.py` holds the CLI runner (a subprocess with a 120 s hard timeout); `tests/conftest.py` only
   fixtures. `pyproject.toml` adds `tests` to the pytest path.
9. **Toolkit version in reports** is the wheel's own version string, `0.1.0` (decision 0001); "v0.1.1" names the streaming
   branch the contract examples come from.
10. **CONCEPTS.md** is not written by this milestone: the workspace assigns it to `ce-compound`, which the team lead runs.
11. **No LICENSE file** is added: the licence is a question for the user.
12. **Bytecode was tracked by mistake.** Four `__pycache__/*.pyc` files entered the history at `04b784a`. They made a fresh
    clone's tree dirty after its first run, which the compose check rejects (`dirty_tree`); they are untracked in the M3
    commits, and `.gitignore` already lists `__pycache__/`.
