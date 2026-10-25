# 0005: Decisions made while implementing M2

Non-product decisions taken inside the plan's KTDs (workspace rule: decisions live in the repo). No product
question arose, and **no hand-written expectation was changed**: the engine (written after the expectations and
the replay were committed) equalled `tests/expected/lineage.json` for every model, singular test and query, and the
replay equalled all ten `expected-impact.json` files, without an edit to either. The order is checked by
`tests/infra/test_commit_order.sh`: expectations `337dee4`, replay `a94a260`, manifest reader `0808049`, engine
`6e468fe`, query files `9d4b87b`.

## The shape of the expected lineage (U4)

The plan leaves the file format to the implementer. The notation is fixed in `tests/expected/README.md` before any
engine code and has two parts that the plan's prose only implies:

- **Compact, not flattened.** Per output column the file lists the references of its projection and its
  per-column extras (FILTER, window partition and order, the right side of a left join); the scope-level
  dependencies (WHERE, GROUP BY, HAVING, DISTINCT, joins, subqueries, inherited rows) are listed once per node as
  `rows`, and apply to every output column. The effective dependencies of a column are its edges plus the node's
  rows (direct wins). The plan's examples ("`bookings` depends on `status` indirectly") read the effective view.
- **`relation.#rows`.** Reading a model inherits that model's row-level dependencies (R, KTD14 table, "Reading any
  column of relation R"). They are expressed as a pseudo column, so a node that only counts rows of R (the mart's
  `count(*)`) still depends on everything that decides R's rows, across nodes.
- **Plain `SELECT DISTINCT`** makes every projected expression a row dependency. The plan's table names only
  `DISTINCT ON`; `fct_booking_fee` reads `select distinct b.booking_id`, and a plain DISTINCT does decide the row set.

## Cases and expected impact

- A case that changes a field defined through a shared `$defs` entry (`id`, `timestamp`) inlines the field
  with its own pattern, so exactly one field changes (`property_id`, `booking_id`, `emitted_at`).
- `expected-impact.json` groups columns by `field=kind[,field=kind]`. Its `possibly_impacted` is derived from
  `depends_on` and is what the replay checks; `engine_unresolved` (the nodes that also fail to resolve because a
  star cannot be expanded over `stg_ledger`: `affected`, `fct_booking`, `fct_booking_event`, the singular tests
  `manifest_counts` and `unique_grain_per_run`) needs the engine and is compared with the engine only.
- The whole-record case lists all 13 fields, including `emitted_at` and `schema_version`, which reach nothing.

## The engine (U7, U8)

- sqlglot 30.37.0 qualifies and expands stars; the walk is ours. Observed behavior the code relies on: `USING`
  becomes `ON COALESCE(...) = ...`; `GROUP BY` ordinals are replaced by the expression, but `DISTINCT ON` and
  `ORDER BY` keep unqualified output aliases (the walk resolves them to their projection); a recursive CTE's
  self-reference is bound to a separate scope over the base branch, which the walk replaces by the result so far
  and iterates to a fixpoint (the control `fixpoint-off` shows a single pass cannot even resolve it).
- Failure codes come from the exception type, or for `ambiguous_column` / `unexpandable_star` from the shape of
  the tree; sqlglot's message text is read once to tell "missing source schemas" (a star or an unqualified column
  over a relation with unknown columns) from other optimizer errors, and is never kept.
- A node that fails after parsing publishes the names of its outermost projection (stars expanded from known
  relations), computed from the unqualified tree, so one unresolved node does not cascade through the
  `(select * from <relation> where run_id = ...)` readers below it.
- Query files: codes `symlink`, `not_utf8`, `too_large`, `unreadable` for a file that cannot be read; the
  directory itself is an input error (`not_a_directory`, `too_many_files`, exit 3). The count of ignored entries is
  returned for the report's notices (M3).
- Generic tests have an attachment, not lineage (R6): they are in `lineage.json` with `attached` only.

## Streaming constructs left unresolved

None. All 19 models (including `fee_decision`: a recursive CTE with a column list and three `USING` left joins),
5 singular tests and 7 queries resolve, so `docs/supported-sql.md` lists no node as unsupported.

## Process

- ce-simplify-code was applied inline (no reviewer agents): the engine's unused state was removed and one test
  that wrote into an ignored directory (which made its control fail before its assertion in a clean clone) now uses
  `tmp_path`.
- The replay runs in the `oracle` service next to the content walk; `tests/test_replay.py` also runs it in `dev`
  against planted errors, because a container cannot swap its read-only mounts.
