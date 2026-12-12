# 0112. The public demo pretends a first run

- Status: Accepted
- Date: 2026-12-12
- Extends: [0101](0101-public-demo.md), [0104](0104-the-first-use-is-a-guided-trail.md)

## Context

A visitor of the public demo (ADR 0101) lands on a dashboard that is already full. Nothing shows how it got that way: the accounts connected, the transactions pulled in, the rules that sorted most of them and the few left for a person. That path is what the guided trail of ADR 0104 teaches a new account, and the demo skips it.

## Decision

The first time a browser opens the demo it goes to `/demo/tour`, a page of four steps that follows the trail's order as if it were happening now, with the demo's own numbers: the accounts appearing one by one, the transactions counted up to the real total, the share the rules sorted against the few left for manual sorting (with a link to them), then the assets.

- It is the frontend alone: it reads accounts, transactions and assets through routes the demo already reaches, and writes nothing. The real trail (`/comecar`) and the first-run conversation are untouched; a normal account never sees the tour, and the page sends anyone who is not a demo visitor to the dashboard.
- Once per browser: `localStorage` key `securo.demo.tour`, set when the tour ends, is skipped or its link to the pending rows is followed. A browser that has it goes straight to the dashboard, also after "Start over".
- Under `prefers-reduced-motion` the animations are skipped and each step shows its end state.
- The demo seed leaves five recent rows without a category (`demo_service.unsorted`), so "what was left" is true.

## Consequences

- The tour pretends: the demo's data was seeded, not connected or imported, and the text says it is a demonstration.
- No table, column or route changes.

## Enforced by

`backend/tests/test_demo.py` (five rows left uncategorized), `frontend/src/pages/demo-tour.test.tsx` (plays for a demo visitor, leaves when seen or not a demo), `frontend/src/pages/demo.test.tsx` (goes to the tour, or the dashboard when seen).
