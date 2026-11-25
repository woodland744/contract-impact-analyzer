# Which relations a node reads, and when it is on the impacted path

The release delta review of `b6be9b9` found four defects that are one question answered four ways: what does a node read,
and is it on the path of a change? This is the single rule that replaces them. It is written before the code and tested by
a matrix (`tests/test_path_matrix.py`) whose expectations were reasoned from this text and committed first.

## The rule

1. **A node's read set** is the manifest's `depends_on` (as relation names) united with every relation its SQL names. SQL
   names are folded the way PostgreSQL folds them: an unquoted identifier is lower-cased, a quoted one is kept exactly. A name
   resolves, as KTD13 says, when schema and name (the database is ignored) match exactly one model, seed, snapshot or source of
   the manifest.
2. **An unqualified name is an unknown relation.** The analysis has no `search_path`: dbt writes every `ref` and `source`
   fully qualified, so an unqualified name in compiled code is hand-written, and which schema it means is exactly what
   cannot be known. Guessing a unique match by name would be a guess; it is not made.
3. **An unknown relation means the node reads anything.** A name that resolves to nothing (unknown name, an unqualified
   name, a quoted name of the wrong case) makes the node's relations unknown: it is possibly impacted on every landed change
   and the report is incomplete (R11, KTD14 step 3). The known relations it also reads still serve the reach of its columns
   when the node resolves; an unresolved node has no columns, so nothing else is kept.
4. **SQL that could not be parsed reads anything** (`parse_error`, `not_a_query`): its relations are unknown, as in 3.
5. **SQL that was never read by design reads what the manifest says**: `unsupported_node` (a seed, snapshot, analysis,
   hook, or ephemeral model) and `not_compiled` have no relations of their own that this tool can see, and dbt's own graph
   (`depends_on`) is all there is. The node is on the path iff its `depends_on` reaches a changed or reached relation; a
   node on the path is possibly impacted, so a snapshot or ephemeral model downstream of a reached model makes the result
   incomplete, and one off the path costs nothing. The difference from 4 is that here the node has a defined, bounded read
   set (dbt computed it), while an unparsable one has none we can trust; making every ephemeral model "read anything" turned
   one ordinary model into exit 2 for every report (a regression of `06de3ca`).
6. **Reach is a fixpoint over read sets.** Column reach is recomputed over all nodes until nothing new is reached (a
   reached column only ever gains rank: indirect to direct), so the result does not depend on the order of nodes in the
   manifest or on a node reading a hard-coded relation that sorts after it, and a cycle terminates. Output order stays fixed.

## Consequences and limits

- Seeds and snapshots are relations a model may read (they resolve as leaves, like sources: qualified columns are
  dependencies on a relation no change reaches, stars over them are unexpandable). Before this, a model reading a seed was
  `unknown_relation`, which rule 3 would have turned into exit 2 for every project that has a seed.
- A manifest entry with no `depends_on.nodes` (dbt 1.12 seeds have only `macros`) has none. Resource types in the reports
  are `<resource_type>:<name>`; the schema accepts any.
- Other manifest sections are not read, by design: exposures, metrics, semantic models, saved queries and unit tests are
  consumers or fixtures, not nodes whose columns a contract change flows through, and `disabled` nodes are not built. A
  consumer outside the analysed graph is therefore not reported; this is a stated limit, not a silent one.
- **Lineage is analysed in an order that does not depend on how nodes are named** (round 4; the round-3 text here said star
  expansion followed manifest order, and explicit columns were worse: a column read from a hard-coded relation that sorted
  later was taken on trust). Nodes are analysed in a topological order over `depends_on` united with the models each node's SQL
  names, depth-first over sorted keys (so ties and cycles resolve the same way every run; an edge back to a node being
  visited is ignored). Belt and braces: a node that reads a **model** whose output names are not available (it is analysed
  before it, or it could not publish names) is unresolved with `upstream_columns_unknown`, never resolved against columns
  nobody checked; the reader is then on the path whenever that model is reached. The distinction: sources and seeds have no
  declared columns anywhere, so qualified columns of them are dependencies by design (documented since M2); a model's columns are
  always knowable, so not knowing them is a fault, not a feature. The check runs after qualification, so a node's own reason
  (`unexpandable_star`, `unknown_column`) wins over it.
- **A cycle through hard-coded names** (`a` reads `b`, `b` reads `a`): the walk from the smallest key reaches the other member
  first, which is analysed before the relation it reads has names: unresolved (`upstream_columns_unknown`); the second member
  then resolves against its names, but reads a possibly impacted node, so it is possibly impacted too. Both are reported
  (exit 2) and neither silently reached or missed. dbt itself refuses such a project, so this only guards against it.
- **Known limits chosen for v0.1.0, not changed here:** an analysis or hook downstream of a reached model is possibly
  impacted (rule 5), so it makes the report incomplete although nothing reads it, and an ephemeral model downstream of a
  reached model does likewise although dbt inlines its SQL into its consumers (which are analysed anyway); every seed is
  listed under `unresolved` (`unsupported_node`, off the path) as noise. Both are honest and broad; listing them as notices
  instead is a v0.1.1 candidate.
- Parse-error nodes are on every landed change's path (rule 4); one unparsable model makes every change that lands exit 2.
  That is honest and broad; narrowing it needs relation extraction from SQL that does not parse, which is not attempted.

## Other decisions in this round

- The README shows `export UID GID=$(id -g)` before the commands, and the CI one-liner reads `toolkit.compatible` with
  `python -c` instead of matching the JSON layout with `grep`; `make readme-check` still runs it.
