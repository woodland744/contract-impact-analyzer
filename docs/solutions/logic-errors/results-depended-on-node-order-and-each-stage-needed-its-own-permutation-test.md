---
title: Results depended on the order of nodes, and each stage needed its own permutation test
date: 2026-12-04
category: logic-errors
module: impact reach (src/contract_impact/impact.py reach), lineage resolution (src/contract_impact/lineage.py analysis_order)
problem_type: logic_error
component: service_layer
symptoms:
  - "A model reading a hard-coded relation that sorted after it in the manifest was silently not reached (exit 1, complete); the same SQL against a relation that sorted earlier was reached"
  - "After reach became a fixpoint, renaming a hard-coded pair of models flipped the result between exit 1 complete (reader not reached) and exit 2 (unknown_column on the path)"
  - "The evidence claimed reach did not depend on manifest order, which held for reach only, not for lineage"
root_cause: logic_error
resolution_type: code_fix
severity: high
tags: [determinism, order-independence, fixpoint, topological-order, hard-coded-relation, permutation-test]
---

# Results depended on the order of nodes, and each stage needed its own permutation test

## Problem

The analyzer has two stages that walk the dbt graph. **Lineage resolution** qualifies each node's SQL against the output columns of the models it reads. **Reach** propagates a change through the column edges. Both walked nodes in the manifest's topological order, computed from `depends_on`. A relation hard-coded in SQL (`select ... from "booking"."wh"."fct_booking"`, not a `ref`) is not in `depends_on`. So a node could be processed before the model it reads, and the outcome depended on how the models happened to be named.

## Symptoms

- **Release delta review 1** (`b6be9b9`), reviewer's probe: `fee_rejection` replanted as `select m.status from published.fct_booking as m`, then a `status` change gave exit 1, complete, with `fee_rejection` not reached. Reading `"booking"."wh"."fct_booking"`, which sorts earlier, it was reached directly. Reach visited the reader before its upstream columns were marked reached.
- **Release delta review 2** (`b889e7a`), reviewer's probe: after reach became a fixpoint, the same class remained in lineage. Take `zz_up = select upper(b.status) from fct_booking` (dbt names the column `upper`, the engine `_col_0`) and `aa_down = select u.upper from "booking"."wh"."zz_up" as u`. The result was exit 1, complete, with `aa_down` not reached. With the names swapped so the reader sorts after, it was exit 2 with `unknown_column` on the path.

  The cause: when the reader was analysed first, its hard-coded relation had no schema yet, and sqlglot does not validate columns of a table with no schema. A wrong column (`u.nope`) also resolved silently when the reader sorted first.

## What Didn't Work

- **Fixing reach alone.** Iterating reach to a fixpoint (decision 0008, rule 6) made reach order-independent, and the evidence said so. The lineage stage had the same dependency on order, and its own order was never permuted in a test.
- **Testing order with the fixture's natural order.** The vendored project uses `ref` everywhere, so `depends_on` order is already correct and no test could fail.

## Solution

Two layers, one per stage, both in `docs/decisions/0008-which-relations-a-node-reads.md`:

1. **Reach is a fixpoint.** `reach` in `src/contract_impact/impact.py` recomputes until nothing new is reached. A reference only gains rank (indirect to direct), so order does not matter and cycles terminate.
2. **Lineage is analysed in an order that follows what the SQL reads.** `analysis_order` in `src/contract_impact/lineage.py` orders nodes by `depends_on` united with the models each node's SQL names. It is depth-first over sorted keys, so ties and cycles resolve the same way every run, and an edge back to a node still being visited is ignored.
3. **Belt and braces.** `check_upstream_columns` makes a node unresolved with `upstream_columns_unknown` when it reads a model whose output names are not available yet. A hard-coded cycle then ends honestly at exit 2, instead of being resolved against columns nobody checked.

The tests permute input order for each stage separately. `test_the_lineage_and_the_result_are_the_same_whatever_the_order_of_the_manifest_nodes` (`tests/test_path_matrix.py`) compares lineage and report fingerprints across reversed order and three seeded shuffles. `test_an_order_cell` covers the reader-sorts-first and reader-sorts-after pairs, by `ref` and hard-coded. The m3 control `analysis-in-manifest-order` restores manifest order and fails at the reader-sorts-first cell. It had to be re-aimed (`b519d94`) at a cell the `upstream_columns_unknown` check cannot cover on its behalf.

## Why This Works

Order independence is a property of each stage, not of the pipeline. A fixpoint fixes a propagation stage. A resolution stage that consumes earlier results needs a correct dependency order, plus a check that refuses to proceed on missing inputs. Permuting the input is the only test that can see either defect, because any one natural order can hide it.

## Prevention

- For every stage that walks a graph, add a test that permutes the input order (reversed and a few seeded shuffles) and compares full outputs. Do this per stage: a passing end-to-end permutation test can still hide a stage whose bad order happens to be compensated.
- Build the walk order from everything a node actually reads, not only from the declared dependency list, and make a node unresolved, never trusted, when an input it reads is not ready.
- Include a fixture node whose dependency is not declared (here a hard-coded relation) when the declared graph is not the whole truth.
- State order claims per stage in evidence. A sentence like "reach does not depend on the order" invites the reader to assume the same for lineage.

## Related

- `docs/solutions/design-patterns/a-structural-completeness-guard-converges-where-case-by-case-fixes-do-not.md`: decision 0008 as a rule-first fix.
- The cross-track `CLAUDE.md` rule "Classify an outcome from state captured when the operation started" is a neighbouring determinism concern for concurrent code; this one is about input order.
