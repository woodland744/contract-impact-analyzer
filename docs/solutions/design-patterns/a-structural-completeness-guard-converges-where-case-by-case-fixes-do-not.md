---
title: A structural completeness guard converges where case-by-case fixes of silent losses do not
date: 2026-12-04
category: design-patterns
module: column lineage (src/contract_impact/lineage.py), impact path (src/contract_impact/impact.py)
problem_type: design_pattern
component: service_layer
related_components: [testing_framework]
severity: high
applies_when:
  - A walker or analyzer must account for every reference in its input, and a skipped one silently weakens the result
  - Review rounds keep finding new constructs the walker never visits
  - Several defects turn out to be one question answered in several places
  - A third-party AST (here sqlglot) can grow new node kinds on upgrade
tags: [completeness-guard, fail-closed, sqlglot, allowlist, silent-loss, rule-first, controls]
---

# A structural completeness guard converges where case-by-case fixes of silent losses do not

## Context

The lineage walk visits the parts of each compiled SELECT it understands. A reference it never visits does not raise an error; the node stays "resolved" with a dependency missing. That gives a complete-looking report that is wrong, which is the one outcome the product forbids.

Three M2 review rounds each found new silent losses:

- **Round 1.** Unread clauses (a named `WINDOW`, set-operation `ORDER BY ... LIMIT`) were ignored. The fix was an allowlist of select arguments (`SELECT_ARGS`, `SET_OPERATION_ARGS` in `src/contract_impact/lineage.py`); anything else is `unsupported_construct`.
- **Round 2.** A correlated reference inside a derived table within a subquery, a named window inheriting from another, and `GROUP BY ALL` all slipped through.
- **Round 3.** A subquery in `LIMIT`/`OFFSET`/`FETCH`, and a whole-row reference (`to_jsonb(b)`, which sqlglot represents as `TableColumn`, not `Column`), still came out resolved.

Round 1 was patched case by case (`dda6329`), and the class did not close, because the walk decided what to look at and nothing checked what it had looked at. Round 2 added the first guard, over column references only (`a7cbbdc`). Round 3 showed the guard itself had blind spots (a whole-row reference is not a column, an unwalked `LIMIT` subquery is not a scope) and widened it to node kinds and nested queries (`1e7daa0`). After that, the final M2 review found no further silent loss.

## Guidance

**Check, after the walk, that everything was accounted for, rather than teaching the walk one more case.**

- **Visited or exempt-with-reason.** Every column reference of every walked scope must be in the set the walk visited, or in a small exemption table where each entry carries a semantic reason. The exemptions here: a plain `ORDER BY` changes neither values nor rows; a left join nothing reads; a CTE or window nothing uses. Anything else makes the node `unsupported_construct`. Nested queries count too: every subquery, derived table or CTE in a completed scope must have been walked or be exempt.
- **Classify node kinds, not just one class.** The first guard counted only `exp.Column` and missed `TableColumn`. The final guard is defined over node kinds:
  - `HANDLED_KINDS`, `INERT_KINDS` and `REJECTED_KINDS` (`src/contract_impact/lineage.py`) classify every reference-bearing kind.
  - A test enumerates sqlglot's reference-bearing kinds and fails when one is unclassified, so a sqlglot upgrade cannot add a kind unnoticed.
  - The enumeration is by name pattern, a stated limit in `docs/supported-sql.md`.
- **Prove the guard with a deliberately broken walk.** `test_the_guard_fails_a_node_closed_when_the_walk_skips_a_column_reference` makes the walk skip aggregate `FILTER` clauses and asserts the node ends unresolved. The m2 control `completeness-guard-disabled` removes the guard and fails at that assertion. Each exemption has a control of its own (`plain-order-by-not-exempt`, `unread-left-join-not-exempt`, `unused-cte-not-exempt`, `unused-window-not-exempt`), so valid SQL is shown not to be rejected.
- **Still fix the common cases properly.** The guard turns unknown shapes into honest "unresolved"; real dbt idioms (correlation through nested scopes, inherited windows) deserve correct lineage, and got a few lines each.
- **Re-aim the controls after a structural fix.** Once the guard exists, a mutation that removes a specific rule is often caught by the guard first. The control still goes red, but at the guard, not at the assertion under test. Two m2 controls had to be re-aimed after the guard landed (`d2b4cc5`), and one m3 control after the upstream-columns check (`b519d94`). The control runner, which checks the failing assertion per control, is what exposed this.

The same move worked for a second question at release time: *which relations does a node read, and is it on the impacted path?* The release delta review found four defects that were one question answered four ways:

- seeds without `depends_on.nodes` crashed;
- ephemeral models were on every path;
- hard-coded relations that sort later were missed;
- unknown relations were dropped.

The fix was to write the single rule first (`docs/decisions/0008-which-relations-a-node-reads.md`), commit a matrix test whose expectations were reasoned from that text (`tests/test_path_matrix.py`, `51e1202`, before the code in `a4e1983`), and only then change the code.

## Why This Matters

Case patches answer "what did this reviewer find"; a guard answers "did we look at everything". Only the second converges, because the input language is larger than any list of probes. The guard also changes the failure mode from silent and wrong to visible and incomplete (exit 2), which is the failure mode this product can live with.

## When to Apply

- The second time a review finds a silent loss of the same class, stop patching and add the guard.
- Whenever an analyzer depends on a third-party AST whose node set you do not control.
- When defects in one area keep disagreeing with each other: write the one rule, then a matrix reasoned from it, then the code.

## Examples

Before (an input of the round-3 shape; it came out as a resolved node with a dependency missing):

```sql
select b.booking_id from "booking"."wh"."fct_booking" b
limit (select count(*) from "booking"."wh"."fct_booking_event" e where e.status = b.status)
```

After: the subquery in `LIMIT` is an unwalked nested query, so the guard makes the node `unsupported_construct`. Independently, `check_limits` rejects a column or subquery there; a test shows that holds even without the guard.

## Related

- `docs/solutions/design-patterns/a-rule-table-shared-by-engine-expectations-and-oracle-is-a-shared-blind-spot.md`: the round-1 finding that started this.
- `docs/solutions/logic-errors/a-fail-closed-default-regressed-into-everything-is-incomplete.md`: the guard's conservative defaults need off-path tests too.
- `docs/supported-sql.md`: the guard, its exemptions and its known limits.
