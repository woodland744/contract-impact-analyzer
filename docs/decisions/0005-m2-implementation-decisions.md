# 0005: Decisions made while implementing M2

Non-product decisions taken inside the plan's KTDs (workspace rule: decisions live in the repo). No product
question arose, and **no hand-written expectation was changed**: the engine (committed after the expectations and
the replay) equalled `tests/expected/lineage.json` for every model, singular test and query, and the
replay equalled all ten `expected-impact.json` files, without an edit to either. The order is checked by
`tests/infra/test_commit_order.sh` (git proves *committed* after, not *written* after; what shows the expectations are right is the review's independent hand derivation of them, and the fix round's semantic tests): expectations `337dee4`, replay `a94a260`, manifest reader `0808049`, engine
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

## Review round (of 0926600): rules the engine and the expectations shared

The review found that the equality of engine and expectations could not catch a wrong rule both share, and one was
wrong: a left join's condition and right-side rows were added only to projection columns, so a row clause reading
the right side (an anti-join) dropped them. No vendored expectation changed: none of the 19 models, 5 singular
tests or 7 queries has such a clause (checked by running `tests/test_lineage_expected.py` after the fix).

- **Order.** `tests/test_lineage_semantics.py` (`2d8e378`) was committed before the fix (15 of its 23 tests failed on
  `0926600` by design); the fix commit (`dda6329`) follows it. To be exact: two of those 15 failures were errors in the
  tests, not in the engine (the `INTO` case and the ambiguous-column test, whose "source" had known columns), corrected in
  `dda6329`, and `dda6329` added four tests (chained left joins, a correlated `EXISTS`, `string_agg ... order by`,
  `TABLESAMPLE`), so 27 tests accompany the fix, not 23 preceding it. Its expectations are reasoned from PostgreSQL semantics, written beside each
  test; there is no database (plan Q3).
- **Fixed:** the left-join rule (any row clause that reads a right side adds that join's condition and rows, and a
  condition that reads another left join adds that one too, also through correlated subqueries); named `WINDOW`
  clauses; `ORDER BY ... LIMIT/OFFSET` on a set operation; unread clauses fail closed (an allowlist of select and
  set-operation arguments; `QUALIFY`, `INTO` and similar are `unsupported_construct`); a sampled or pivoted table
  fails closed; an unqualified column in a select that joins a relation of unknown columns is `ambiguous_column`.
  Query files: an unreadable directory is `unreadable` (exit 3), files open with `O_NONBLOCK` and the type is checked
  on the opened descriptor, and the 1,000-file cap stops the walk.
- **Sweep of the rule table for the same class (a dependency attached to projections only):**

| Rule or construct | Outcome |
|---|---|
| Left join, row clause reads the right side (WHERE, GROUP BY, HAVING, DISTINCT, ORDER BY+LIMIT, later ON, subquery) | was wrong; fixed; tests for each |
| Chained left joins, condition reading an earlier right side | fixed; test |
| Correlated subquery reading a right side | fixed; test |
| Left join inside a CTE or derived table feeding an outer filter | right (the columns carry the extras); test |
| Full join | right (condition in rows, both sides inherit); test |
| Right join | fails closed (`unsupported_construct`); test |
| Left join read only by projections | right, unchanged |
| EXISTS and IN subqueries, HAVING subquery | right; tests |
| LATERAL, UNNEST, VALUES in a FROM | fail closed; test |
| Rollup, cube, grouping sets | right (their expressions are row dependencies); tests |
| Window frame, named window, window in an aggregate FILTER | named window was missed, fixed; the others right |
| `ORDER BY` inside an aggregate (`string_agg(x order by y)`) | y is part of the value: direct; test |
| Set operation `ORDER BY`/`LIMIT`/`OFFSET` | was missed; fixed; test. `INTERSECT`/`EXCEPT` fail closed |
| TABLESAMPLE and PIVOT on a table | fail closed; test |
| `QUALIFY`, `INTO`, other unread clauses | fail closed by allowlist; tests |

Each fix has a control in `scripts/m2_controls.sh` that removes it and fails at the semantic test's assertion.

## Delta review round (of c61fbc4): the completeness guard

The delta review found a third silent loss of the same class (a column reference the walk never visits, node still
"resolved"): a correlated reference inside a derived table or CTE within a subquery, and a named window defined from
another one; plus `GROUP BY ALL`. Patching cases was not enough, so the primary fix is a **structural guard**.

- **What counts as accounted for.** Every `Column` of every walked select or set operation (nested scopes are checked
  as scopes of their own; named-window definitions are excluded and read when used) and every window-name reference
  must be in the set of node identities the walk visited, or in an exemption table with a reason. Three exemptions, all
  semantic (see `docs/supported-sql.md`): a plain `ORDER BY`, the condition of a left join nothing reads, and CTEs and
  windows nothing uses. Output aliases resolved in `ORDER BY`/`GROUP BY`/`DISTINCT ON` count as visited through their
  projection. Anything else makes the node `unsupported_construct`.
- **Fixed properly, not only failed closed** (a few lines each, with semantic tests): correlation now marks the alias
  as read by every scope between the reference and the scope that defines it, and a window follows its base windows to
  the end of the chain (an unknown or circular base fails closed). `GROUP BY ALL` and any other unread `GROUP BY`
  argument fail closed.
- **Proof.** The guard test (`test_the_guard_fails_a_node_closed_when_the_walk_skips_a_column_reference`) makes the walk
  skip aggregate `FILTER` clauses and shows the node ends unresolved; the control `completeness-guard-disabled` removes
  the check and fails at that assertion. The exemption test and its control show valid SQL (plain ORDER BY, an unread left
  join, an unused CTE or window, a union ORDER BY without LIMIT) is not rejected. The vendored equality tests require
  zero unresolved nodes among the 19 models, 5 singular tests and 7 queries, and pass: the guard fires on none of them.
  The reviewer's two probes are covered by `test_a_correlated_reference_inside_a_derived_table_of_a_subquery...` and the
  CTE form, in the toy schema (same SQL shape), expectations committed in `daf1267` before the change.
- No hand-written expectation changed.

## Second delta review round (of fbfa404): the guard over node kinds, queries and limits

Two blind spots of the guard: it counted only `exp.Column`, and it checked only scopes the walk had walked. A subquery in
`LIMIT`/`OFFSET`/`FETCH` was never walked, and a whole-row reference (`to_jsonb(b)`; sqlglot turns the bare relation
name into `TableColumn` once qualified) is not a `Column`. Both came out resolved with a dependency missing.

- **The guard is now defined over node kinds** (`HANDLED_KINDS`, `INERT_KINDS`, `REJECTED_KINDS` in `lineage.py`,
  described in `docs/supported-sql.md`): a completed scope may contain only classified reference-bearing kinds. Rejected
  kinds (whole-row references, pseudocolumns, positional columns, lateral, values, lambdas, commands, table functions,
  sampled tables) make the node `unsupported_construct`. A test lists every reference-bearing kind sqlglot defines (by
  name pattern, DDL-only kinds excluded) and fails when one is in none of the three sets, so a sqlglot upgrade cannot add
  one unnoticed. The sets are an allowlist of what the walk understands for the kinds that bear references; they are not a
  list of every sqlglot class (several hundred, nearly all of them inert operators and functions whose arguments the
  generic traversal reads).
- **Nested queries:** every query nested in a completed scope's own tree (subquery in any position, derived table, CTE)
  must have been walked, or be exempt (an unread CTE; the source of an unread left join; anything inside an exempt
  subtree). A scope the walk never visits can no longer hide a column.
- **LIMIT, OFFSET, FETCH:** fixed both ways: the guard sees the unwalked subquery, and `check_limits` rejects a column or
  a subquery there explicitly (a test shows it holds without the guard).
- **Forms checked for the guard and found right or now fail closed:** `Dot` and `Bracket` chains and composite field access
  (traversed), `count(*)` (inert star), qualified and unqualified stars (expanded before the walk, otherwise
  `unexpandable_star`), pseudocolumns, `Anonymous` functions (arguments traversed), placeholders and parameters (inert),
  subqueries in every argument position (walked or the node is unresolved), whole-row `::text` casts and `array_agg(t)`
  (rejected).
- **A derived table's plain `ORDER BY`** feeding an outer `LIMIT` or an order-sensitive aggregate is not tracked: SQL leaves
  that order unspecified, so it is recorded as a limit in `docs/supported-sql.md` rather than failed closed.
- **Controls** (m2): one for each exemption (plain ORDER BY, unread left join and its source, unused window, unused CTE),
  for the node-kind classification, the rejected kinds, the unwalked-query check and the LIMIT check.
- **Open (user decision, not made here):** the exemption of an unread left join, and the fact that a read left join's
  condition reaches only the right-side columns, assume at most one right-side match per left row (plan KTD12). Row
  multiplication is not modelled. The docs and the exemption reason now say so; the behaviour and the vendored
  expectations are unchanged until the decision is made.

## The fan-out assumption is stated (user decision, 2026-12-04)

Question (P2-3 of the second delta review): a left join keeps every left row but repeats it once per right-side match, and
the analyzer assumes at most one match (plan KTD12, "row multiplication is not modelled"). Options: state the assumption, or
model fan-out (which would change vendored expectations). **The user decided: state the assumption**; keep the behaviour, no
fan-out modelling, no vendored expectation changes, never silently. KTD12 and the plan's Assumptions are unchanged; this
decision is the reference that qualifies them.

- **Output.** Every node's lineage carries `assumptions`: one entry for each left join where the assumption was made, in
  deterministic order (right alias, relations, keys, read): `right` (the alias), `read` (some projection column reads the
  right side), `relations` (the relations on the right), `left_keys` and `right_keys` (the columns the join condition reads on
  each side, as references). It changes neither the exit code nor completeness. M3 surfaces it as a report section and a
  note in the human text (plan U10, a user-approved change).
- **Which joins are listed (refined the same day).** Not only joins nothing reads: the assumption is made whenever the node's
  *row set* is taken not to depend on the join, i.e. whenever the join's condition and right-side rows are not part of the
  node's row dependencies. That is every left join, read by projection columns (`read` true) or by nothing (`read` false),
  except those a row clause reads (WHERE, GROUP BY, HAVING, DISTINCT, ORDER BY with LIMIT, a later ON, a subquery), whose
  condition is already in `rows`. A join pulled into `rows` through another join's condition (chained) counts as in `rows`.
  Nested scopes: a join inside a CTE, derived table or subquery is attributed to the node that contains it, and only scopes
  the walk completed are listed (an unused CTE is not).
- **Source exemption removed (`973e015`).** The first version exempted the right-side source of an unread left join from the
  guard's nested-query check. Computing the join keys walks that source anyway, so the exemption was redundant and its control
  could not fail; only the condition's columns still need an exemption (and keep their control).
- **Expectations.** Added by hand, before the engine change that emits them (`b94c18c` empty lists, then the eight) (`tests/expected/lineage.json`:
  `assumptions` per node; every `expected-impact.json`: an `assumptions` map for its impacted nodes). Every existing edge,
  row, column and impact is unchanged. The vendored project has **8**, found by reading the SQL and checking each against the
  rule (none has its right side in a row clause): `fct_booking` c and p, `fct_booking_fee` b and p, `fee_decision` k, p (in
  its `reversals` CTE), run and rv; all `read` true. The list is pinned two-sided (engine against file, and the exact pairs).
  The first commit of the eight (before the engine change) listed `rv` before `run`, but the sort puts `run` first; that
  ordering slip was corrected in the same commit as the engine change, and is not a change of meaning.
- **The replay checks them too:** the assumptions of the impacted nodes (`tests/test_replay.py`, control
  `replay-ignores-assumptions`).

## Closing the last review notes (M2 accepted at `25a7ad2`)

- The `relations` of an assumed join come from the right alias's source (a leaf relation, or what its derived scope is built
  from), not from the key columns, so `left join u on true` still names `u`. The eight vendored entries are unchanged.
- The kind-coverage test still discovers reference-bearing sqlglot kinds by name pattern. Inverting it (every sqlglot
  expression class classified) would need a list of several hundred inert operators and functions, which is not worth its
  upkeep while sqlglot is pinned to one exact version; the limit is written in `docs/supported-sql.md`. An upgrade re-runs the
  whole lineage equality.
- `LIMIT` without `ORDER BY` is listed among the known limits.
