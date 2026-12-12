# 0113. The public demo pretends a first run

- Status: Accepted
- Date: 2026-12-12
- Extends: [0101](0101-public-demo.md), [0104](0104-the-first-use-is-a-guided-trail.md)

## Context

A visitor of the public demo (ADR 0101) lands on a dashboard that is already full. Nothing shows how it got that way: the accounts connected, the transactions pulled in, the rules that sorted most of them and the few left for a person. That path is what the guided trail of ADR 0104 teaches a new account, and the demo skips it.

## Decision

The first time a browser opens the demo it goes to the real guided trail (`/comecar/transactions`, ADR 0104), with the same header, five steps and screens. Only the first step pretends: the bank "connects" (the trail's own syncing card for a few seconds), then the transactions are "in", with a line of the demo's own numbers (accounts and rows). The rest reads what the demo already holds: how many the rules sorted and the five left to sort (the rules step, with its groups), the suggested budget, the subscriptions, the assets and net worth.

- Frontend alone, in `onboarding-trail.tsx`: `pretend` is true for a demo visitor whose browser has no `securo.demo.tour` in `localStorage`. The steps before the current one show as done, whatever the demo's rows say. The trail for any other account is unchanged.
- The key is set when the visitor finishes (the last step's button), or leaves with "Do this later"; leaving then writes no mark. A browser that has it goes straight to the dashboard from `/demo`, also after "Start over".
- Under `prefers-reduced-motion` the first step shows its end state at once.
- The demo seed leaves five recent rows without a category (`demo_service.unsorted`), so what the rules step says was left is true.

## Consequences

- The connection pretends: the demo's data was seeded, not connected or imported. The accounts and import options are not offered on the first step in the pretend run.
- No table, column or route changes.

## Enforced by

`backend/tests/test_demo.py` (five rows left uncategorized), `frontend/src/pages/onboarding-trail.test.tsx` (the pretend first step with the demo's numbers, leaving marks the tour as seen and writes nothing, a normal account unchanged), `frontend/src/pages/demo.test.tsx` (goes to the trail, or the dashboard when seen).
