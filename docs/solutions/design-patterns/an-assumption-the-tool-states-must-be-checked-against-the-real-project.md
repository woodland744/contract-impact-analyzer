---
title: An assumption the tool promises to state must be checked against the real project, or the listing can be empty
date: 2026-12-04
category: design-patterns
module: lineage assumptions (src/contract_impact/lineage.py record_assumptions), report assumptions section
problem_type: design_pattern
component: service_layer
severity: medium
applies_when:
  - A user accepts a known limitation on condition that the tool states it in its output, never silently
  - The rule that decides when the limitation applies is written before it is run on real data
  - The fixture used for tests is the real project, but the rule is first tested on toy inputs
tags: [assumptions, fan-out, left-join, transparency, user-decision, real-data-check]
---

# An assumption the tool promises to state must be checked against the real project, or the listing can be empty

## Context

The analyzer assumes a left join matches at most one right-side row per left row: row multiplication ("fan-out") is not modelled (plan KTD12). The second M2 delta review raised it, and the user decided on 2026-12-04 to keep the behaviour but state the assumption in every report, never silently (`docs/decisions/0005-m2-implementation-decisions.md`, "The fan-out assumption is stated").

The first implementation (`d3dadba`) listed each left join *whose right side nothing reads*. That matched how the question had been framed in review, an unread left join exempted from the completeness guard. On the vendored project it listed nothing. Every one of the project's eight left joins is read by a projection column, so the commit's own message recorded "the vendored count is 0".

The assumption was still being made for all eight. A read left join's condition reaches only the right-side columns, which assumes at most one match just as much. A user who asked for "never silently" would have received reports with an empty assumptions section on the very project the tool was built for.

## Guidance

- **Define the listing by when the assumption is made, not by the case that raised it.** The rule became: list every left join whose condition and right-side rows are not part of the node's row dependencies. That covers joins read by projections (`read: true`) and joins read by nothing (`read: false`), and excludes joins a row clause reads, whose condition is already in `rows`.
- **Run the definition on the real project before calling it done, and pin the count.** The eight vendored entries were derived by hand from the compiled SQL (`abdea41`, before the engine change `f995390`):
  - `fct_booking` c and p;
  - `fct_booking_fee` b and p;
  - `fee_decision` k, run, rv, and p in its `reversals` CTE.

  They are pinned two-sided: engine against `tests/expected/lineage.json`, plus the exact pairs.
- **An empty "stated assumptions" list on real data is a red flag, not a pass.** It can mean the tool never makes the assumption, or that the definition misses where it does. Decide which from the SQL, not from the empty output.
- **Give each part of the rule a control:** `assumption-not-recorded`, `read-flag-not-recorded`, `row-clause-join-listed-as-assumed`, and `replay-ignores-assumptions` for the replay's check of impacted nodes' assumptions.

## Why This Matters

The user traded modelling accuracy for transparency. A transparency feature that is empty in practice gives neither. It also looks finished, because all its tests pass on the toy inputs it was designed from, so the gap survives unless someone runs it on the data users have.

## When to Apply

- Any "known limitation, stated in the output" decision: assumptions, approximations, skipped inputs, degraded modes.
- Any reporting feature whose first tests use synthetic inputs built to trigger it.

## Examples

On the vendored project, `fct_booking` left joins `dim_customer_history` (alias `c`) and reads `c.segment` in a projection.

- First definition: not listed, because it is read.
- Final definition: listed, as `tests/expected/lineage.json` pins it: `{"right": "c", "read": true, "relations": ["dim_customer_history"], "left_keys": ["stg_ledger.booked_at", "stg_ledger.customer_id"], "right_keys": ["dim_customer_history.natural_key", "dim_customer_history.valid_from", "dim_customer_history.valid_to"]}`.
- The report's assumptions section and human note show it for every impacted node.
