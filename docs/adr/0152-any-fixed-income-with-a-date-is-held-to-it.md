# 0152. Any fixed income with a date is held to it

- Status: Accepted
- Date: 2026-12-14
- Supersedes: [0150](0150-fixed-rate-and-long-fixed-income-is-held-to-its-date.md)

## Context

ADR 0150 held to its date a fixed-rate bond, a Treasury bond with a date, a debenture and any fixed income a year or more away, and left a post-fixed CDB under a year away `liquid`, on the reading that the data does not say which CDBs have a grace period and a short one is probably redeemable any day. The person's own account is the opposite: the Mercado Pago CDB at 120% of the CDI, which matures on 2027-01-18, is held to its date. A holding that carries a maturity date has a term; reading it as money available tomorrow overstated the liquid reserve.

## Decision

- **A fixed income with a maturity date still ahead is `until_maturity`**, whatever its class (`rf_pos`, `rf_pre`, `rf_inflation`), its indexer, its issuer or how near the date is. The special cases of ADR 0150 (fixed rate, Treasury, debenture, 365 days) collapse into this one rule and `HELD_TO_MATURITY_DAYS` is gone.
- **One with no date, or a date already past, is `liquid`**: there is nothing to hold it to. A bank reserve (cofrinho, ADR 0151) has no date and stays liquid.
- Classes, indexers and rates do not change: only the liquidity read from them. A person whose CDB really can be redeemed any day corrects it with `propose_classify_assets` or the form, as before.

## Consequences

- The shares by liquidity move on the Analysis tab (portfolio, all wealth, exposure): value passes from `liquid` to `until_maturity` for the fixed income that matures within a year. The totals and the shares by class do not move.
- The liquid reserve of the Commitments block (ADR 0134) falls by those holdings, so the month the installments pass it can come sooner.
- A holding moves back to `liquid` once its date passes.
- The assistant reads the same: the descriptions of `list_assets` and `get_portfolio_allocation` say it.
