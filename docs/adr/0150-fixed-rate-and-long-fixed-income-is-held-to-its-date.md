# 0150. Fixed-rate and long fixed income is held to its date

- Status: Superseded by [0152](0152-any-fixed-income-with-a-date-is-held-to-it.md)
- Date: 2026-12-14
- Builds on: [0132](0132-what-a-holding-is-derived-and-overridden.md), [0134](0134-commitments-against-the-liquid-reserve.md)

## Context

ADR 0132 derives each holding's liquidity: fixed income other than the Treasury, with a maturity still ahead, is `until_maturity`; the Treasury is always `liquid`, since it can be sold any day at the market price. On real data that put a fixed-rate Treasury bond months from its date, and an inflation-linked one years away, in the liquid slice, next to money that can be used tomorrow, and put a CDB with daily liquidity, redeemable any day, in the held-to-date one. The person reads fixed-rate and long fixed income as money held to its date: selling early takes the market price, which can be below what was put in, so it is not a reserve.

## Decision

- **A fixed-rate bond is held to its date.** A holding of class `rf_pre` with a maturity ahead is `until_maturity`, the Treasury included.
- **Anything a year or more from its date is held to it.** A fixed-income holding whose maturity is 365 days or more ahead is `until_maturity`, whatever its indexer and whether or not it is the Treasury (`HELD_TO_MATURITY_DAYS` in `asset_classification.py`).
- **A debenture is held to its date**, at any distance (recognised by `DEBENTURE` in the name or the provider's subtype).
- **A Treasury bond with a date is held to it**, post-fixed or inflation-linked too, even under a year away.
- **The rest stays liquid.** A post-fixed or inflation-linked CDB less than a year from its date (the Mercado Pago CDB at 120% of the CDI, with daily liquidity), and any holding with no date or a date already past, is `liquid`. The data does not say which CDBs have a grace period, so a short one is read as redeemable; the person corrects it with `propose_classify_assets` or the form.
- Classes, indexers and rates do not change: only the liquidity read from them.

## Consequences

- The shares by liquidity move on the Analysis tab (portfolio, all wealth, exposure): value passes from `liquid` to `until_maturity`. The totals and the shares by class do not move.
- The liquid reserve of the Commitments block (ADR 0134), the money in the accounts plus the holdings that can be sold any day, falls by those holdings, so the month the installments pass it can come sooner.
- A CDB moves back to `liquid` when its date comes under a year, so the slice changes with the calendar.
- The assistant reads the same: `list_assets` and `get_portfolio_allocation` say what makes a holding `until_maturity`.
