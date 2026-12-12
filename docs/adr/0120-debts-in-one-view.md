# 0120. Everything owed in one view, with interest apart from bills

- Status: Accepted
- Date: 2026-12-12
- Builds on: [0079](0079-the-cash-plan-pays-cards-by-their-bills.md), [0082](0082-income-against-consumption.md), [0115](0115-a-recurring-transaction-can-pay-a-loan.md)

## Context

What a person owes was spread over several screens: a loan's contract schedule on its account, card bills on the recurring page, installments in their overview, interest only inside each loan's split payments. Nothing answered how much is owed in all, what it costs a month, how much of the income it takes, how much goes to interest, and when it ends. Adding everything up would mislead: a card bill paid on time costs nothing and is not debt in the sense that matters, and an installment already charged to the card sits in the card's balance too.

## Decision

- **One read, nothing stored.** `debt_overview_service.build_debt_overview` (`GET /api/forecast/debts`, the `get_debt_overview` MCP tool, the `/dividas` page) reads what the other services already know: `account_service.get_accounts` and `get_loan_schedule`, `loan_schedule`, `installment_overview_service.installment_overview`, `income_consumption_service.build_income_consumption`. No table, no setting.
- **Two blocks.**
  - *With interest*: a `loan` account with a rate above zero, or with no rate entered yet (`missing_terms` says what the schedule lacks); a card whose charges of about the last 45 days include interest (revolving credit); a `checking` account below zero (overdraft).
  - *Without interest*: what each card holds today (`card_bill`), the installments of a purchase not yet charged (`installments`), and a `loan` account at a rate of exactly zero.
  The summary's `total_debt` is the first block only; `total_commitments` the second; `grand_total` both.
- **No double count between a card and its installments.** An installment purchase counts only its installments dated after today: the new `uncharged_amount` of `InstallmentPurchase`. A manual card's line is its balance today, which holds the installments charged and nets the bills paid. A connected card's balance is the bank's, the limit used, which also holds the installments still to come (seen on real data: a card with 22,875 in installments left reported 25,240 used), so that card's `uncharged_amount` comes off its line. A card on a shared credit line (`shared_balance_group`) is counted once, less the installments of every card on the line.
- **Interest.** For a loan with its terms, the interest still to pay and that of the next 12 months come from the real balance paying what the contract asks (`loan_schedule.remaining_interest`), so a loan ahead of schedule owes less; interest paid in the last 12 months is the interest of the split payments (`MortgagePaymentAllocation`), or the schedule's when no payment was split (marked as an estimate). Card and overdraft interest is read from the charges' words (`juros`, `rotativo`, `encargo`, `mora`, `interest`; on a checking account also `iof` and `overdraft`); IOF alone on a card is the tax on a purchase abroad and does not count. The next 12 months of that interest are the last three months' charges times four, marked as an estimate.
- **Monthly cost and income.** `monthly_cost` is the loan payments plus the installments due next month (the overview's first committed month). `income_share` is it over the average income of the last three closed months of Income × Consumption, so the two screens agree on what income is; none without income.
- **An informal loan is a manual loan account at zero rate.** Money borrowed from a person is a manual `loan` account with `loan_interest_rate = 0`, its loan and repayments transfers to and from it. It shows in the second block with `open_since`, the day its balance last went below zero, and disappears when repaid. Reading it from a category instead would need a flag on the category and every repayment filed under it, and net worth would keep counting the borrowed money as the person's own.
- **A loan account at zero balance is not listed.**

## Consequences

- The demo gets a car loan and a loan from family, opening balances only, so its other screens move only where a loan account counts (net worth, total balance, the cash-flow report's balance).
- The installments overview and its MCP read carry `uncharged_amount`.
- Revolving credit and overdraft depend on how the bank words its charges; a bank that does not name them is not detected.
- The cash-flow report counts loan accounts in its balance, so a loan shows there as a negative balance; this decision does not change it.
- A payoff simulation (avalanche, snowball, extra monthly payment) and notices for revolving credit, overdraft and a high income share are left for later.
