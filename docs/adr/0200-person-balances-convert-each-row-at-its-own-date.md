# 0200. A person's balance converts each row at the rate of its own date

- Status: Accepted
- Date: 2026-12-19
- Builds on: [0027](0027-amount-in-account-currency.md), [0184](0184-one-balance-per-person.md)

## Context

`balance_service.compute_balances` keeps a group's ledger per currency, which is right for the history of each charge. Each line also carried `amount_in_default_currency`, but that was the line's net **converted at today's rate**, one line at a time. Two things followed. A person who is owed in dollars and in reais showed numbers that moved every day with the exchange rate, even if nothing was charged or paid. And a payment made in the group's default currency was settled against the lines of its own currency only, so the Divisões screen (which reads the lines) and the People page (which adds them) could show different figures for the same person.

## Decision

Every split share and every settlement is converted to the group's default currency **at the rate of its own date** (`Transaction.date`, `GroupSettlement.date`), the way `amount_primary` does for rows (ADR 0027). A line's `amount_in_default_currency` is the sum of those dated conversions for its currency, so:

- the lines of one person add up to **one balance in the default currency**, the same figure on every screen and in `get_group_balances`;
- a payment in reais lowers the person's balance as a whole, instead of only the BRL line;
- the per-currency `amount` of each line is unchanged, so the history of each charge stays.

A row with no stored rate keeps the fallback the lines always had (`fx_rate_service.convert`).

## Consequences

- A person's balance stops moving with today's rate. It moves when a row is added or when a missing rate is later stored.
- A debt in another currency is valued at the rate of the day it was charged, so paying it in reais may leave a small difference that is the exchange gain or loss. It is not corrected on its own.
- The windows of ADR 0176 and the cash plan read the native amounts and are unchanged.
- Changes a number on the screens that sum the lines and in `get_group_balances`; checked with `qa_snapshot.py` before and after (ADR 0116).
