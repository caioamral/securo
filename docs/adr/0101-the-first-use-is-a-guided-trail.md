# 0101. The first use is a guided trail of five steps

- Status: Accepted
- Date: 2026-12-11
- Extends: [0072](0072-first-run-conversation.md), [0078](0078-the-assistants-first-look-at-the-first-data.md), [0100](0100-new-workspaces-start-with-their-countrys-rule-packs.md)

## Context

After the first-run conversation (ADR 0072) the dashboard showed a checklist of first steps, each a link to a page: accounts, import, bank, budget, goal, invite. For someone nobody showed the product to, nothing said that the rules categorize on their own, the budget had to be built from nothing, the reports sat in a menu, and Assets and net worth were rarely found.

## Decision

- **Five steps in a fixed order**, each using what the one before left (`frontend/src/lib/onboarding-trail.ts`, page `frontend/src/pages/onboarding-trail.tsx`, route `/comecar/:step`):
  1. **Transactions**: connect a bank or import a file, through the pages that already do it. While a bank's first sync runs, the step waits and polls the first steps' progress.
  2. **Rules**: how much the rules already categorized (with the country's packs a new workspace starts with, ADR 0100), and what is left, grouped by the words its descriptions share. Each group gets a rule with one click: a `regex` on those words in order, anchored at the start (`onboarding_trail_service.group_key`), with the category the assistant suggested for that group when it did (ADR 0076), applied to the existing transactions.
  3. **Budget**: each expense category's monthly average of the last closed months (`get_budget_suggestions`), split between the accounts and the cards by how it was paid over the last 90 days, as the budgets page does (ADR 0081). Housing, taxes, investments, transfers and income come switched off, as in the first finding (ADR 0072). One `POST /api/budgets/batch` creates it, recurring, with `card_amount`.
  4. **Recurring**: the card subscriptions already detected (`card_recurring_service`, a cached view), their monthly and yearly total, a price rise, the scheduled bills, and the average share of income left over.
  5. **Assets and net worth**: a short form per kind (home, vehicle, investments, other) and the net worth report.
- **Progress comes from the rows** (`getting_started_service`: transactions, a budget, an asset). The two steps that leave no row, the rules reviewed and the insight seen, and dismissing the trail are kept on `Workspace.onboarding["trail"]` (`onboarding_trail_service.mark`, `POST /api/onboarding/trail/{rules|insight|dismissed}`), the first time only. No migration: the column is JSON.
- **The trail opens when the first-run conversation ends** (`frontend/src/components/app-layout.tsx`), unless the person chose where to go (connect the bank, import a file), which still wins, or skipped the whole conversation (`OnboardingResult.skipped`), which lands on the dashboard. From then on, **the dashboard's first-steps card offers the trail** at the step left open while it is neither finished nor dismissed (`TrailResumeCard`); after that the card is the checklist it was.
- **Every step reads data already in the database, in a handful of queries.** `GET /api/onboarding/trail/uncategorized` is three aggregates and one join over at most `GROUP_SCAN` distinct descriptions; `GET /api/onboarding/trail/budget` is the budget suggestion plus two aggregates; the recurring step reads the cached views. Nothing waits on a model or a provider: the assistant's suggestion shows only when it already exists. The page prefetches the next step's data while the current one is open.
- The routes are closed to access tokens (ADR 0012): the trail is the app's own screen.

## Consequences

- A new workspace goes from an empty dashboard to categorized transactions, a budget, a first insight and its net worth without anyone showing them the product.
- A viewer never sees the trail; the page sends them to the dashboard.

## Enforced by

`backend/tests/test_onboarding_trail.py` (the group key, coverage and groups, the assistant's suggestion on a group, the marks kept once and next to the conversation's answers, a viewer refused, an asset ticking its step, five thousand transactions read in at most five queries, the budget's accounts and card split); `backend/tests/test_getting_started.py`; `frontend/src/pages/onboarding-trail.test.tsx`; `frontend/src/components/getting-started-card.test.tsx`.
