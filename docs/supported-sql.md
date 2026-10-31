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

## Outside the subset: reason codes

| Code | Raised when |
|---|---|
| `parse_error` | the text does not parse, the parse recurses too deeply, or any other failure while parsing or qualifying (the message is never kept) |
| `not_a_query` | the compiled code is not exactly one query (a `DO` block, several statements) |
| `unknown_relation` | a table is neither a manifest model (by schema and name) nor a bound source (R11, KTD13) |
| `unexpandable_star` | a `*` over a relation whose columns are unknown (a source, or a node that could not publish its names) |
| `ambiguous_column` | an unqualified column that two sources of its select could hold, including a join of a model with a source whose columns are unknown |
| `unknown_column` | a column that no source of its select holds |
| `unsupported_construct` | `INTERSECT`, `EXCEPT`, a right join, `LATERAL`, `UNNEST` or `VALUES` in a `FROM`, a sampled or pivoted table, a `USING` that qualification left in place, a subquery in a projection list, and any select or set-operation clause the walk does not read (`QUALIFY`, `INTO`, ...) |
| `not_compiled` | a model or singular test whose manifest entry has no compiled code |
| `unsupported_node` | a seed, snapshot, analysis or ephemeral model |

A node that fails after parsing still publishes the output column names of its outermost projection (stars expanded
from resolved upstream outputs), with no column edges, so that readers of it can still expand their stars. Only a node
whose names cannot be told (for example `select * from` a source) makes the stars over it `unexpandable_star`.

## Streaming constructs

All 19 models, 5 singular tests and 7 metric queries of the vendored project resolve, including `fee_decision`
(a recursive CTE with a column list and three `USING` left joins), `unresolved_keys` (a `UNION ALL` of five branches)
and the `DISTINCT ON ... ORDER BY` of `fct_booking`. No construct was left unresolved.
