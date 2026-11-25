# Supported SQL

The analyzer reads the compiled SQL of a dbt project (and query files) with sqlglot 30.37.0, postgres dialect, and
follows columns through its own walk over the qualified syntax tree (`sqlglot.lineage` follows projections only and is
not used). Anything outside the subset makes **that node's** lineage unresolved, with a stable reason code and never
the parser's message (R9, R15). The tables below are checked by `tests/test_lineage.py` and `tests/test_lineage_expected.py`.

## How a dependency is classified

Each output column of a node has edges to columns of the node's immediate relations, and the node has row-level
dependencies that apply to every output column. A reference is `relation.column`; `relation.#rows` stands for the row
set of a model that the node reads.

| Where the column appears | Applies to | Kind |
|---|---|---|
| Projection expression, including CASE conditions and function or aggregate arguments | that output column | direct |
| `WHERE`, `HAVING`, `GROUP BY` (positions and output aliases resolved) | every output column | indirect |
| Inner, cross or full join condition (`ON`, `USING`) | every output column | indirect |
| Left join condition | the output columns that read the right side; and, when `WHERE`, `GROUP BY`, `HAVING`, `DISTINCT`, an `ORDER BY` under `LIMIT` or a later join condition reads the right side, every output column (the join then narrows rows like an inner join) | indirect |
| `DISTINCT ON` expressions; `ORDER BY` when the select has `DISTINCT ON`, `LIMIT` or `OFFSET` | every output column | indirect |
| Plain `SELECT DISTINCT` (an extension of the plan's table) | every projected expression, as row dependencies | indirect |
| Aggregate `FILTER (WHERE ...)` | that aggregate's output column | indirect |
| Window `PARTITION BY` and `ORDER BY`, inline or in a named `WINDOW` clause | that window expression's output column | indirect |
| `UNION ALL` | output column i takes column i of every branch with that branch's kinds; each branch's row dependencies apply to every output column | per branch |
| `UNION` (distinct) | as `UNION ALL`, and every branch column is also a row dependency | indirect |
| `ORDER BY` on a set operation, when it has `LIMIT` or `OFFSET` | the ordered output columns of every branch, as row dependencies (an ordinal or an output name; anything else is unresolved) | indirect |
| Subquery in `WHERE` or `HAVING` (correlated or not) | everything it reads, and its own row dependencies, for every output column | indirect |
| Reading a relation | inherits that relation's row dependencies: `R.#rows` for a model, the rows of a derived table or CTE (for the right side of a left join, only the columns that read it) | indirect |
| Composition across hops | direct only when every hop is direct; when several paths reach a column, direct wins | |

Plain `ORDER BY` (without `DISTINCT ON`, `LIMIT` or `OFFSET`) is not a dependency: it changes neither values nor
the set of rows. `*` and `alias.*` are expanded from the upstream node's resolved output columns. A CTE that is
never read contributes nothing (it stays in the manifest's `depends_on`, which dbt records).

A recursive CTE (`WITH RECURSIVE ... UNION ALL`) is iterated to a fixpoint, because sqlglot binds the self-reference
to the base branch only.

## The completeness guard

The stated guarantee is: **a resolved node has read every column reference in its SQL.** After the walk of a
statement, for every select and set operation the walk completed:

- every column reference and window-name reference of it (not those of nested queries, and not the definitions of named
  windows, which are read when a window uses them) must have been visited, tracked by the identity of the syntax node,
  or be exempt for a stated reason;
- every nested query (subquery in any position, derived table, CTE) must have been walked, or be exempt;
- every node kind that can name a column, a relation or a row is **classified**: handled by the walk (`Column`, `Dot`,
  `Bracket`, `Struct`, `Star` as the argument of `count`, `Subquery`, `Table`, `Unnest`, ...), inert (identifiers, variables,
  parameters, placeholders, type parameters), or rejected, which makes the node `unsupported_construct`:
  whole-row references (`to_jsonb(t)`, `row_to_json(t)`, `t::text`), pseudocolumns, positional columns, lateral, values,
  lambdas, commands, table functions and sampled tables. `tests/test_lineage_semantics.py` fails when sqlglot has a
  reference-bearing node kind that is in none of the three lists, so an upgrade cannot add one silently.

`LIMIT`, `OFFSET` and `FETCH` may hold a literal, a parameter or arithmetic on them; a subquery or a column in them
makes the node unresolved. The exemptions:

| Exempt reference | Why |
|---|---|
| A plain `ORDER BY` (no `DISTINCT ON`, `LIMIT` or `OFFSET`), on a select or a set operation | changes neither values nor the set of rows |
| The condition of a left join whose right side nothing reads (its source is walked to find the keys) | it is attached to no column and no row dependency, so it cannot change any dependency the node reports (fan-out aside, below) |
| A CTE nothing reads, and a named window nothing uses | never evaluated |

An output alias named in `ORDER BY`, `GROUP BY` or `DISTINCT ON` counts as visited when it is resolved to its projection.

### Known limits

- The order of a derived table or CTE is not tracked: `select ... from (select ... order by y) d limit 5` and
  `array_agg(d.x)` over such a table drop `y` (SQL leaves that order unspecified, PostgreSQL in practice keeps it).
- A few constructs are rejected conservatively and make the node unresolved (never silently resolved): `IN (VALUES ...)`,
  `::regclass` casts and composite field access such as `(b).field`.
- `LIMIT` without `ORDER BY` returns arbitrary rows, so no column decides which rows survive; nothing is attributed to it.
- The node-kind classification (above) finds reference-bearing sqlglot kinds by name pattern, so a new sqlglot kind whose name
  matches none of the patterns would not be flagged by that test. sqlglot is pinned to one exact version
  (`requirements.in`), so an upgrade is a deliberate act that re-runs the lineage equality over the whole project.
- **Fan-out is assumed away, and every such join is listed.** A left join keeps every left row but repeats it once per right-side
  match. The analyzer assumes at most one match (plan KTD12) and takes the node's row set not to depend on the join. Every
  left join where that assumption was made appears in the node's `assumptions`: its right alias, whether a projection column
  reads the right side (`read`), the relations on the right and the key columns of both sides, in deterministic order. A join
  whose condition is a row dependency of the node (a `WHERE`, `GROUP BY`, `HAVING`, `DISTINCT`, `ORDER BY` under `LIMIT`, a
  later join condition or a subquery reads its right side) is not listed: nothing is assumed there. The assumption changes
  neither the exit code nor completeness. Joins inside CTEs and subqueries are attributed to the node that contains them.

## Which nodes are on the impacted path

A node's read set is its `depends_on` plus every relation its SQL names, after PostgreSQL identifier folding (unquoted: lower
case; quoted: exact), and a relation resolves by schema and name only (an unqualified name is unknown, since there is no
`search_path`). An unknown relation or an unparsable query reads anything (on the path of every landed change); SQL that is
never read (`unsupported_node`, `not_compiled`) reads its `depends_on`; reach is a fixpoint, independent of manifest order.
The rule and its reasons: `docs/decisions/0008-which-relations-a-node-reads.md`. Known limits: an analysis, hook or ephemeral model
downstream of a reached model is possibly impacted (the report is incomplete, exit 2) although nothing reads it or dbt inlines
it into its consumers, and every seed is listed under `unresolved` as `unsupported_node` (off the path, no effect on the exit
code). Not analysed by design: exposures, metrics,
semantic models, saved queries, unit tests and disabled nodes.

## Outside the subset: reason codes

| Code | Raised when |
|---|---|
| `parse_error` | the text does not parse, the parse recurses too deeply, or any other failure while parsing or qualifying (the message is never kept) |
| `not_a_query` | the compiled code is not exactly one query (a `DO` block, several statements) |
| `unknown_relation` | a table is neither a manifest model (by schema and name) nor a bound source (R11, KTD13) |
| `unexpandable_star` | a `*` over a relation whose columns are unknown (a source, or a node that could not publish its names) |
| `ambiguous_column` | an unqualified column that two sources of its select could hold, including a join of a model with a source whose columns are unknown |
| `upstream_columns_unknown` | the SQL reads a model whose output column names are not available (it is analysed first in a cycle through hard-coded names, or the model could not publish its names); a column of it is never taken on trust. Reported only when the node otherwise qualifies, so its own reason codes (such as `unexpandable_star`) win |
| `unknown_column` | a column that no source of its select holds |
| `unsupported_construct` | `INTERSECT`, `EXCEPT`, a right join, `LATERAL`, `UNNEST` or `VALUES` in a `FROM`, a sampled or pivoted table, a `USING` that qualification left in place, a subquery in a projection list, any select, set-operation or `GROUP BY` clause the walk does not read (`QUALIFY`, `INTO`, `GROUP BY ALL`, ...), a window defined from an unknown or circular base window, and any column reference the completeness guard finds unread |
| `not_compiled` | a model or singular test whose manifest entry has no compiled code |
| `unsupported_node` | a seed, snapshot, analysis, hook or ephemeral model: its SQL is never read; its read set is the manifest's `depends_on` |

A node that fails after parsing still publishes the output column names of its outermost projection (stars expanded
from resolved upstream outputs), with no column edges, so that readers of it can still expand their stars. Only a node
whose names cannot be told (for example `select * from` a source) makes the stars over it `unexpandable_star`.

## Streaming constructs

All 19 models, 5 singular tests and 7 metric queries of the vendored project resolve, including `fee_decision`
(a recursive CTE with a column list and three `USING` left joins), `unresolved_keys` (a `UNION ALL` of five branches)
and the `DISTINCT ON ... ORDER BY` of `fct_booking`. No construct was left unresolved.
