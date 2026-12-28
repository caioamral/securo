# 0139. Payouts read from the account they were paid into, and counted in the return

- Status: Accepted
- Date: 2026-12-13

## Context

A stock's dividends and interest on equity (JCP), a real estate fund's income and a bond's coupon are part of what a holding earned. Without them the portfolio's return (ADR 0133) reads only the price: a holding that paid 6% a year and kept its price looks flat. Portfolio apps list these payouts per holding and count them in a total return.

The bank connection already brings them, as credits on the investment account, with the holding's ticker in the description: `JUROS S/ CAPITAL - À VISTA s/ ITAUUNIBANCOPN N1 - ITUB4`, `DIVIDENDOS - À VISTA s/ ALUPAR UNT N2 - ALUP11`, `CUPOM - DEB VAMOS LOCAÇÃO - Venc.: 2031-10-15 VAMO34` (with `IRRF - ... VAMO34`, the tax withheld, as a debit next to it). These rows are the money that arrived, net of the tax on interest on equity, on the day it arrived.

Pluggy also lists `INTEREST` and `AMORTIZATION` rows among a holding's investment transactions, which `backend/app/providers/pluggy.py` drops. Whether a broker fills them, gross or net, and how far back, is not known yet. Typing payouts by hand was ruled out: the person will not keep them.

## Decision

- **A payout is a link from an account transaction to its holding**: table `asset_incomes` (migration 181, model `backend/app/models/asset_income.py`), one row per transaction (unique `transaction_id`), with the holding, the kind (`dividend`, `jcp`, `income`, `coupon`, `amortization`, or `tax` for the tax withheld) and the transaction's amount (negative for the tax), currency and date. `transaction_id` is nullable so a later source with no account row can use the same table.
- **Found by the ticker, never typed**: `backend/app/services/asset_income_service.py` (`match`) reads the workspace's credits whose description names a payout and the debits that name a tax withheld, and links each to the one holding whose ticker, or the code the connection reported for a bond (not an ISIN), is a word of the description. A row that names no payout, or no single holding, is left alone; between a sold holding archived and the one held now, the one held now. `match` runs at the end of every sync, so a payout seen before its holding had a ticker is linked once it has one, and it is idempotent: a row edited into something else loses its link.
- **The transaction is not touched.** It stays in the account's balance and keeps counting as income in the cash flow and the reports; this is not the contribution link of ADR 0090, which takes a row out of income. The payout only says which holding the money came from.
- **Counted in the return as money taken out**: `_cash_flows` in `backend/app/services/portfolio_performance_service.py` records each day's net payouts as a withdrawal from the holdings when asked (`include_incomes`), and the performance screen and the Analysis tab ask. The time-weighted return becomes the total return. The "Invested" line (`portfolio_invested_service.py`) does not count them: it is what was put in and taken out by buying and selling.
- **Shown**: `GET /api/assets/incomes` (the last 12 months unless a range is given, optionally one holding) with each payout and each holding's net total; a Payouts card on the Analysis tab, a payouts column and total in the month by month return (`incomes`, `incomes_total`), and the holding's payouts in its detail. MCP read `list_asset_incomes`; `get_portfolio_monthly_returns` carries the month's payouts.
- **The account is the source.** Pluggy's `INTEREST` rows stay dropped. If they are used later, they are matched against the links already made (same holding, a date nearby, a close amount, gross or net) and only what matches none is added, which would cover the time before the account's history and banks whose descriptions carry no ticker. That decision waits for real rows to look at.
- **Not backed up**: the links are derived from the transactions, which are; the next sync links them again.
- **The demo** has a real estate fund that pays into the checking account every month.

## Consequences

- The return of a portfolio with payouts goes up by what they paid; nothing else that shows a number changes. Income in the cash flow, the dashboard and the reports is the same: the rows were already there.
- A stock's price drops on the ex-date, before the payment lands; the return reads the drop a few days before the payout that offsets it. The month's total is right once both are in it.
- A broker that credits payouts without the ticker gives no link. Payouts before the account's first synced transaction are not there.

**Against the original project (2026-12-28).** It later built its own payouts on a table of the same name (`asset_incomes`), typed by hand or by a rule and counted in the return on the ex-date and before tax. This fork keeps its own, read from the account and net on the payment day: both together would count the same money twice. The original's Income tab, its "link to asset" rule action and its counting of payouts in the return are left out of every merge.

## Enforced by

- `backend/tests/test_asset_incomes.py`: the descriptions read, the links made and dropped, the tax netted, the return with a payout.
- `backend/tests/test_mcp_asset_income_tools.py`.
- `frontend/src/components/asset-incomes.test.tsx`.
