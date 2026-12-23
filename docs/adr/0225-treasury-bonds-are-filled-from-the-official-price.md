# 0225. A synced Treasury bond is filled in from the Treasury's official prices

- Status: Accepted
- Date: 2026-12-23
- Extends: [0211](0211-filled-in-holding-values.md), and the Tesouro Transparente row of [0016](0016-outbound-calls-and-no-telemetry.md)

## Context

ADR 0211 fills in the days before a holding's first value from a market's closes, and needs trades to know how much was held on each day. Fixed income a bank reports was left out. A Tesouro Direto bond is fixed income with a public price for every business day since it was issued, in a file the app already reads for today's price. But banks usually send it without trades: a name, a maturity date, the units, the purchase date and the total paid. So its earlier months stayed out of the monthly return (ADR 0222).

## Decision

- **The bond is found by its title and maturity date**, both from the bank (`treasury_symbol` in `backend/app/services/treasury_bond.py`). The person picks no symbol. A name that fits no title, or more than one, is not offered.
- **Only bonds that pay everything at maturity**: Tesouro Selic, Prefixado and IPCA+. One that pays interest along the way (Juros Semestrais, Renda+, Educa+) drops in price at each payment, and without the payments the return would read that as a loss.
- **A bond without trades is taken as one purchase only if the official prices confirm it.** What was paid per unit must be within 3% of that day's price, and the bank's first value within 2% of units × price. Bonds bought in parts at different prices, or partly redeemed, usually fail one of the two, and then nothing is stored. With trades, the ledger rules of ADR 0211 apply unchanged.
- **What is stored counts as stored.** Each day keeps the price, the value before tax and the value after it. With no trades there is nothing to replay, so readers use those amounts, and a later redemption does not rewrite the past. If the bank starts sending trades, the ledger decides again and only the price is used.
- **Net of tax when the bank reports it net.** If the first value came with a higher gross value, the earlier days take the income tax off the gain by the time held (22.5% up to 180 days, 20% up to 360, 17.5% up to 720, then 15%). Otherwise the net worth would drop on the first reported day. The return is measured before tax.
- **No fake trades.** The purchase is assumed for the check and never written to the ledger.
- **The file is read line by line from disk.** It is about 15 MB and 180,000 rows. It is downloaded to an unnamed temporary file, kept for six hours, and read keeping only one bond's rows: about 2 MB of memory. Today's price reads the same copy.
- **The person's click waits for it.** The download takes about 20 seconds, once for all bonds, and the dialog says so. In the single container the worker runs in windows hours apart (ADR 0097), and nothing a person asks for waits on it.
- `TESOURO_DIRETO_ENABLED` off means no offer and no call. In ADR 0016's list:

| Call | Where | Happens only when |
|---|---|---|
| Tesouro Transparente (the price file) | `providers/tesouro_direto.py` | also when someone fills in a Treasury bond, with `TESOURO_DIRETO_ENABLED` on |

## Alternatives considered

- **Writing the purchase as a trade.** The bank's trades, if they came later, would add to it and double the bond.
- **Growing the bond by its contracted rate.** It would hide the market's moves, and the official price exists.

## Consequences

- Net worth on past days starts to include these bonds from the purchase, once someone fills them in. Removing the values undoes it.
- Two purchases at nearly the same price on different days can pass as one: the days between them would show the full amount.
- A holding linked by the person to a Treasury symbol, with trades, can now be filled in too, by the rules of ADR 0211.
- Private fixed income (CDB, debentures) has no public price and stays as it was.

## Enforced by

`backend/tests/test_treasury_price_history.py` and `backend/tests/test_tesouro_direto_provider.py`.
