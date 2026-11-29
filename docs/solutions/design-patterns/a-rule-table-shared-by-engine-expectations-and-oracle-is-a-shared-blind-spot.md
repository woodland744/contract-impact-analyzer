---
title: A rule table shared by the engine, the hand-written expectations and the oracle is a shared blind spot
date: 2026-12-04
category: design-patterns
module: column lineage (src/contract_impact/lineage.py, tests/expected/, oracle/replay.py)
problem_type: design_pattern
component: testing_framework
severity: high
applies_when:
  - Hand-written expectations and an independent replay are the proof that an engine is right
  - The expectations were written by applying a documented rule table to a fixture
  - The fixture does not exercise every rule the table states
  - A wrong rule would make the output silently incomplete rather than fail
tags: [test-oracle, expectations, lineage, left-join, semantic-tests, independence]
---

# A rule table shared by the engine, the hand-written expectations and the oracle is a shared blind spot

## Context

The plan's proof for column lineage had three parts:

- hand-written expected lineage for every node of the vendored dbt project (`tests/expected/lineage.json`), committed before any engine code;
- an isolated replay that never sees `src/` and recomputes every case's impact (`oracle/replay.py`);
- the engine, which must equal the expectations exactly.

All three agreed, the controls passed, and the commit order was proven. The M2 review still found a P1. A left join's condition and right-side rows were added only to projection columns. So when a row clause (`WHERE`, `GROUP BY`, `HAVING`, `DISTINCT`, `ORDER BY ... LIMIT`, a later `ON`) read the right side, the join condition was dropped. The reviewer's probe, an anti-join over the vendored relations (`left join c ... where c.natural_key is null`), came out resolved but missing `fct_booking.customer_id`. A model written that way would get a complete report saying a `customer_id` change does not reach it. No vendored model has such a clause, so no shipped result was wrong, but ordinary dbt SQL would have been.

Nothing caught it, because all three parts used the same classification rules: `tests/expected/README.md` and `docs/supported-sql.md`. The expectations conform to the rules, the replay recomputes from the expectations, and the engine implements the rules. None of them asks whether a rule is right. The vendored project has no anti-join, so no fixture node shows the error, and every mutation control broke engine code that the expectations would catch, not the rule itself.

## Guidance

- **Treat "engine equals expectations" as proof of conformance only.** It shows the engine applies the stated rules to the fixture. It says nothing about the rules where the fixture is silent.
- **Add semantic tests whose expected answers come from the language, not from your rule table.** Write each expectation from PostgreSQL semantics, with the reasoning beside the test, on toy SQL built to hit each rule. Include SQL the fixture never uses. Here that is `tests/test_lineage_semantics.py`, committed before the fix (`2d8e378`, then `dda6329`): anti-join, left join filtered on its right side, chained left joins, correlated `EXISTS`, named `WINDOW`, set-operation `ORDER BY ... LIMIT`.
- **Have the reviewer derive the expectations independently, by hand, from the compiled SQL.** In M2 every vendored edge matched. That hand derivation is what showed the fixture expectations were right; the commit order only shows they were committed first.
- **After one wrong rule, sweep the table for its class.** The class here was "a dependency attached to projections only". The sweep in `docs/decisions/0005-m2-implementation-decisions.md` (the review-round table) checked every rule and construct for it, and found named windows and set-operation `LIMIT` wrong in the same way.
- **Give each semantic fix a control that fails at the semantic test**, not at the fixture equality test.

## Why This Matters

The analyzer's core promise is that it never reports "no impact" for something it did not understand. A wrong rule breaks that promise silently, on ordinary dbt SQL such as anti-joins. Three independent-looking checks that share one rule table give the confidence of three and the coverage of one. The same pattern recurred in later rounds: correlation through nested scopes, inherited named windows, `GROUP BY ALL`, and subqueries in `LIMIT` all slipped past fixture equality, and each was caught only by SQL from outside the fixture.

## When to Apply

- Any proof built from expectations that were derived by applying the project's own rule table.
- Any oracle that recomputes from those expectations rather than from an independent source of truth, such as running the SQL. Here a database oracle was declined by the user to keep the project small, which is exactly when semantic tests carry the weight.
- Before calling a rule table "verified" because the fixture passes.

## Examples

Before: the only lineage tests were `tests/test_lineage_expected.py`, the equality of engine output with `lineage.json` over 19 models, 5 singular tests and 7 queries. A wrong left-join rule passed it.

After: `tests/test_lineage_semantics.py` holds toy-schema cases. The anti-join case is

```sql
select t.a from wh.t as t left join wh.u as u on u.k = t.k where u.x is null
```

and the test asserts the row dependencies `{u.x, u.k, t.k}`, reasoned from PostgreSQL: the `WHERE` reads the right side, so the join condition, not only the filtered column, decides which rows survive. The m2 control `left-join-right-side-filter-ignored` removes the fix and fails at this test's assertion.

## Related

- `docs/solutions/design-patterns/a-structural-completeness-guard-converges-where-case-by-case-fixes-do-not.md`: the next three rounds, where case patches stopped converging.
- streaming-reference-platform `docs/solutions/test-failures/oracle-needs-cases-where-the-wrong-rule-disagrees.md`: the same idea for metric fixtures. A rule is tested only where the wrong rule would give a different answer.
