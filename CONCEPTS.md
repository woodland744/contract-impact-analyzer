# Concepts

> Shared domain vocabulary for this project — entities, named processes, and status concepts with project-specific meaning. Seeded with core domain vocabulary, then accretes as ce-compound and ce-compound-refresh process learnings; direct edits are fine. Glossary only, not a spec or catch-all.

## The change

### Contract change
An old and a new version of one data contract, compared to find what downstream reads the fields that changed. The compatibility verdict on the change belongs to the data-contracts toolkit; this project reports reach, never a second verdict.

### Toolkit verdict
The data-contracts toolkit's decision on a contract change (compatible, incompatible or review required), carried into the report unchanged. It never changes this tool's exit code, so a breaking change that reaches nothing still exits 0, and CI gates compatibility separately. A toolkit decision that the contract is invalid, or an error, stops the run as an input error and produces no impact report.

### Changed field
A top-level contract field whose definition differs between old and new, compared by type so that an integer and a decimal of the same value differ, or which a toolkit finding names. Compatible changes count: a widened enum is a changed field even though the toolkit raises no finding for it.

Each changed field carries its evidence (a definition change, a requiredness change, toolkit finding codes, or whole-record).

### Whole-record change
A change the toolkit reports for the contract as a whole rather than one field, such as a changed cross-field rule. It marks every field as changed.

## Binding and landing

### Binding
The explicit, hand-maintained statement of which source columns hold each contract field, for one source table, together with the compile configuration the analysed manifest was built under. Names are never matched implicitly: a contract field and a warehouse column with the same name may be unrelated.

### Landing
Where a changed field ends up in the warehouse: in listed source columns, not landed, unresolved, or undeclared (a change to fields the contract does not declare).

- **Not landed:** a field the binding declares as stored nowhere. A field that exists only in the new contract and has no binding is reported as not landed, because nothing downstream can read it yet.
- **Unresolved:** a field of the old contract that the binding omits, or a binding to a source the manifest lacks.

## Lineage

### Column lineage
For each output column of a model, singular test or query file, the upstream columns it depends on and whether each dependency is direct or indirect. It is derived from the SQL that dbt compiled and only narrows the dependency graph dbt itself records; it never adds safety the graph would not give.

### Direct dependency
An upstream column the output column's value is computed from, including columns in the conditions of a CASE expression and the arguments of functions and aggregates.

### Indirect dependency
An upstream column that decides which rows or groups appear rather than the value itself: filters, join conditions, grouping, aggregate filters, DISTINCT ON, ordering under a row limit, and window partitioning or ordering. A path is direct only when every hop is direct. When a field reaches a column by several paths, direct wins.

### Row dependencies
The dependencies that decide a node's row set and so apply to every one of its columns. Reading any column of a relation inherits that relation's row dependencies, so a node that only counts rows still depends on everything that filtered them.

### Read set
The relations a node reads: the dependencies dbt records for it, together with every relation its SQL names, folded the way PostgreSQL folds identifiers. A name that resolves to nothing known makes the read set unknown, and the node is then treated as reading anything.
*Avoid:* reads, dependencies (when the relation-level set is meant)

### Never-read SQL
A node whose SQL this tool deliberately does not analyse: a seed, snapshot, analysis, hook, ephemeral model or uncompiled node. Its read set is exactly what dbt records for it, never "anything", so one ephemeral model does not make every report incomplete.

### Fan-out assumption
The standing assumption that a left join matches at most one right-side row per left row, so a change that only multiplies rows through a join is not reported as reaching it. The tool never makes this assumption silently: every left join of an impacted node whose condition is not already a row dependency is listed in the report, whether a column reads its right side or nothing does. Joins that a row clause reads are not listed, because their condition is already a row dependency.

## Reach and completeness

### Reach
The set of columns a changed field flows into, computed from the field's landed source columns along column lineage until nothing new is reached. It does not depend on the order of nodes in the manifest.
*Avoid:* blast radius, impact set

### Impacted node
A model, test or query file with at least one reached column. A generic test is impacted when the column it tests is reached.

### Unresolved
A node or field whose lineage or landing could not be determined, always with a stable reason code (the SQL does not parse, names an unknown relation or column, holds a star that cannot be expanded, uses a construct outside the supported subset, reads a model whose columns were not yet known, and so on). An unresolved node still publishes its output column names when its outermost projection allows, so stars over it downstream still expand.

### On the impacted path
An unresolved node is on the impacted path when its read set reaches a changed or reached relation, or when it reads anything and at least one changed field landed; an unresolved field is on the path only when it is a changed field. Only unresolved items on the path make a report incomplete. Those off the path are listed and cost nothing.

### Possibly impacted
An unresolved node on the impacted path, or any node downstream of one, reported as impacted in all its columns because its lineage cannot narrow the answer.

### Complete report
A report with nothing unresolved on the impacted path, so its list of impacted nodes is the whole answer. An incomplete report (exit 2) is a lower bound and never reads as "no impact".

### Completeness guard
The check that every column reference and nested query of an analysed node was visited by the lineage walk, or is exempt with a stated semantic reason (a plain ordering, an unread left join's condition, an unused CTE or window). Anything else makes the node unresolved, so an unvisited reference can never yield a resolved node with a dependency missing.

## Proof

### Expected lineage
The hand-written lineage of every model, test and query of the vendored streaming project, together with each change case's expected impact, written before the engine existed. It proves the engine conforms to the stated rules. It cannot prove the rules are right; semantic tests do that.

### Replay
The independent recomputation of every change case's impact from the expected lineage and the binding, run where the analyzer's code is absent. It shares the classification rules with the engine, so it catches a wrong expectation or a wrong engine, not a wrong rule.

### Semantic test
A lineage test on SQL built to exercise one rule, whose expected answer is reasoned from PostgreSQL semantics rather than from this project's rule table. It is the only check that can catch a rule the engine, the expectations and the replay share.

## Flagged ambiguities

- "Unresolved" applies to nodes and to fields, with different on-path rules: a node by its read set, a field only when it changed.
