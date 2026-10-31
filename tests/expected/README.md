# Expected lineage

Hand-written before any lineage code existed (plan KTD18). Each entry was read from the compiled SQL of the
vendored dbt project (`fixtures/streaming/manifest.json`, built in `full` mode) and the metric queries, never from
raw Jinja and never from a tool. The files here are mounted read-only into the oracle container, which recomputes
every case's impact from them without seeing the analyzer.

## `lineage.json`

One entry per node, keyed `model:<name>`, `test:<name>` (generic tests drop dbt's hash suffix) or `query:<file>`.

| Key | Meaning |
|---|---|
| `depends_on` | relations the node reads: the manifest's `depends_on` for models and tests, the relations named in the SQL for queries. Models by name, sources as `source_name.table` |
| `columns` | the node's output columns, in order |
| `edges` | per output column, the columns of the node's immediate relations it is computed from, as a list of references |
| `rows` | the references that decide which rows the node outputs |
| `attached` | a generic test only: the model column it tests (it has no lineage of its own, R6) |

A reference is `relation.column`. A leading `~` marks an indirect dependency; without it the dependency is direct.
`relation.#rows` is the pseudo column "the row set of that relation": a node that reads relation R inherits R's
row-level dependencies, so `R.#rows` is reached when any reference in R's own `rows` is reached.

### What goes where

- **`edges`, direct:** columns in the projection expression, including CASE conditions and function and aggregate arguments.
- **`edges`, indirect:** an aggregate's `FILTER (WHERE ...)`; a window's `PARTITION BY` and `ORDER BY` (for that
  window's column only, named windows included); and, for a column that reads the right side of a LEFT JOIN, the
  join condition and the right relation's row-level dependencies. A left join alone never narrows the left side's
  rows, so it is not in `rows` by itself ...
- **... until a row clause reads its right side.** `WHERE`, `GROUP BY`, `HAVING`, `DISTINCT`, `ORDER BY` under a
  `LIMIT` and a later join condition that read a column of a left join's right side see only the rows the condition
  matched (an anti-join, `left join ... where r.id is null`, is decided by the condition). Then that join's
  condition (both sides) and its right relation's row-level dependencies are in `rows`, and so is the condition of
  any other left join that condition reads.
- **`rows`:** `WHERE`, `GROUP BY` (positions resolved), `HAVING`, `DISTINCT` and `DISTINCT ON` expressions (plain
  `DISTINCT`: every projected expression), inner, cross and full join conditions and `USING`, `ORDER BY` when the
  select has `DISTINCT ON`, `LIMIT` or `OFFSET`, everything a subquery in `WHERE` or `HAVING` reads (and its inherited
  rows), set operations (each branch's rows apply to every output column), and the inherited `R.#rows` of every
  relation read outside a left join's right side. Plain `ORDER BY` is not a dependency; `ORDER BY` on a set
  operation under a `LIMIT` or `OFFSET` makes the ordered output columns (each branch's) row dependencies.
- A reference can appear both in a column's `edges` (direct) and in `rows`: the effective kind of a column is its
  best kind, direct over indirect, over its `edges` and the node's `rows`.
- Subqueries, CTEs and derived tables are flattened: references always name columns of the node's immediate
  relations (models and sources), never of an inner scope. Relations that appear only in an unused CTE (as in
  `affected`) contribute nothing; they remain in `depends_on` because dbt records them.
- Composition: a path is direct only when every hop is direct. When a column is reached by several paths, direct wins.

## Cases and expected impact

`tests/cases/<case>/` holds `new.contract.yaml` (the baseline with one edit; the two vendored examples are used
as they are), `case.json` (the edits, the changed fields and whole-record flag, the planted override of
`star-from-source`) and `expected-impact.json`. `expected-impact.json` groups each impacted node's columns by
`field=kind[,field=kind]` (fields sorted); a generic test's one column is its attached column.
`possibly_impacted` and `engine_unresolved` belong to the planted-star case: the first is derived from `depends_on`
alone (and is what the replay checks), the second also needs the engine's star expansion, so only the engine is
compared with it.
