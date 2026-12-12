# 0117. Detected card subscriptions count in the month close and the opened category

- Status: Accepted
- Date: 2026-12-12

## Context

Subscriptions charged on a card are detected from the charges themselves (`card_recurring_service.detect_card_recurring`): the Assinaturas screen, the budget suggestions (ADR 0108), the cash plan and the card bills already read them. Two screens did not. The month close (ADR 0086) listed only the price changes of registered recurring transactions, and its cancel decision and the savings it later checks (ADR 0087) were keyed by `recurring_id`. The opened category of Orçado vs. realizado (ADR 0081) listed in "Esperado" only registered recurring transactions. A person who never turned a card subscription into a recurring transaction did not see its price rise when closing the month, and saw nothing expected in the subscription's category.

## Decision

- **The month close reads detected card subscriptions** next to the registered ones (`month_close_service._card_price_changes`, the charges from `card_recurring_service.subscription_charges`). A subscription whose last charge in the month differs from the last one before it, by more than `PRICE_RISE_MIN_SHARE`, is listed as dearer or cheaper, with `key` (the detection key, e.g. `netflix:monthly`) and no `recurring_id`. Subscriptions whose amount varies are left out, and one whose charges are linked to a recurring transaction is left to that recurring transaction, so it is never listed twice.
- **A decision names a recurring transaction or a key.** `MonthCloseSubscriptionDecision` takes `recurring_id` or `key`, one of the two. `_savings` checks a cancelled card subscription by its key: it held while no charge of that subscription came after the close.
- **The opened category expects detected card subscriptions** (`budget_report_service._card_subscriptions_expected`), as `BudgetDetailExpected` with `key` and no `recurring_id`: done with the month's charges, otherwise late or upcoming on the day of the last charge, from the first month it was charged and only while it is active. They are never guessed or linked to a transaction: there is no recurring transaction to link to.

## Consequences

- Turning a card subscription into a recurring transaction is no longer needed for it to show in these two screens; it still is for a schedule, a planned amount or a loan.
- The MCP tools `get_month_close` and `get_budget_category_detail` return the same items, with `key`.
- Detection runs on the month's reads, so a subscription the detector does not recognise (too few charges, an amount that varies) is not listed.

## Enforced by

`tests/test_card_subscriptions_planning.py` (dearer, cheaper, listed once when registered, cancel held and still charging, expected done and upcoming), `tests/test_mcp_card_subscriptions_planning.py`, `src/pages/month-close.test.tsx` (the decision sent by key).
