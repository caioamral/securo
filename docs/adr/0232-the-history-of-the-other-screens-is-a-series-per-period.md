# 0232. The history of the other screens is a series per period

- Status: Accepted
- Date: 2026-12-24
- Builds on: [0198](0198-history-of-each-screens-top-figures.md), [0204](0204-history-button-and-variation-notice.md)

## Context

ADR 0198 kept the head figures of three screens and left the others for later. Most of those show figures of a month or of a bill. Kept as one series, the turn of the month or the close of a bill would read as a huge variation, and the notice of ADR 0204 would fire for something that is only the calendar. A spending total of the month under way also grows many times over in its first days.

## Decision

- The cash plan, Budget vs. actual, Income × Consumption, the Statement, the Money Map, Debts, the card bills and Budgets keep their head figures, with extractors that only read the answer (`app/services/number_history_service.py`).
- A month's or a bill's figures carry the period in the question (`question.period`), so each period is a series of its own. Parts of the question that do not change the head figures (the month or bill opened) are left out of it, and a screen narrowed to some accounts keeps nothing.
- Figures that only add up while their month is under way (actual, income, expenses, consumption, result, spent) are kept and shown, and never raise a notice.
- Scheduled and Splits have no cached view, the Cash flow tab is gone (#307) and Accounts has no total at its head, so they keep nothing.
- The screens with a "whose part" choice show the history of their default one.

## Consequences

- Each of these screens, worked out with changed figures, costs one insert more; the request's own statements do not change.
- A figure that is one of the running ones can move a lot without a notice; the History dialog still marks it.

## Enforced by

`tests/test_number_history_screens.py`.
