# 0132. What a holding is: derived from what is known, set by the person over it

- Status: Accepted
- Date: 2026-12-13

## Context

A portfolio read by class (fixed income on the CDI, on inflation, at a fixed rate, stocks, real estate funds, abroad, funds, pension, crypto, property, things still being paid off) needs every holding to say what it is. `Asset.type` does not: a holding a bank connection brings arrives as `investment`, with no ticker, and the type has no place for an indexer or a contracted rate.

What the connection reports says much more. Pluggy sends `type` and `subtype` (FIXED_INCOME and CDB, EQUITY and REAL_ESTATE_FUND, MUTUAL_FUND and PENSION_FUND), the stock's `code`, and the rate the way contracts read: `rateType` (CDI, SELIC, IPCA, IGPM), `rate` (the % of the indexer, or the fixed rate when there is no indexer) and `fixedAnnualRate` (the spread). It is all kept in `Asset.external_metadata` and was never read. Other connections, and every manual holding, send nothing of the kind; for those the name often says it ("Tesouro IPCA+ 2029", "LTN", "BBAS3").

What is derived can be wrong, and the sync rewrites a holding's fields on every run.

## Decision

- **Four columns the person owns** on `assets` (migration 179): `asset_class`, `indexer` (`cdi`, `selic`, `ipca`, `igpm`, `pre`), `indexer_pct` ("110% do CDI" is 110) and `fixed_rate` ("IPCA + 6%" is 6, "pré 12%" is 12), all optional. The sync never writes them, so what the person set survives every run.
- **What a holding is, derived on read** by `backend/app/services/asset_classification.py` (pure functions, no queries), in this order, and the first that answers wins:
  1. the class the person set, or the class their indexer implies;
  2. the connection's report (`external_metadata`): fixed income by its indexer, stocks and ETFs by subtype and currency, funds and pension;
  3. the holding's type (`real_estate`, `vehicle`, `pre_construction` and `consortium` as being paid off, `crypto`, `stock`, `fund`, ...);
  4. the name (Tesouro and its titles, LTN, NTN-B, "IPCA+", tickers like `BBAS3` and `HGLG11`, PGBL and VGBL);
  5. `other`.
  The rates follow the same order: the person's first, then the report's. The result says which step answered (`source`: `manual`, `provider`, `type`, `name`, `default`), so a screen and the assistant can tell a fact from a guess.
- **Liquidity is derived and never set**: property, vehicles, holdings being paid off, pension and anything valued by what was paid into it are `illiquid`; fixed income other than the Treasury with a maturity still ahead is `until_maturity`; the rest is `liquid`.
- **The sync fills what it can into the fields it already owns**: a Pluggy EQUITY or ETF position takes its `code` as `ticker` (when it reads as one) and its type (`stock`, `etf`, `fund`) while the holding is still `investment`, so a broker's trade import matches it by ticker instead of creating a second holding.
- **Shown everywhere the holding is**: `AssetRead` carries the four columns and `classification`; the asset form sets them, "automatic" by default, saying what automatic resolves to; the row shows the class and the rate. The MCP `list_assets` returns `classification`, and `propose_classify_assets` sets or clears the four columns on many holdings at once.

## Consequences

- No number changes: the classification is a new reading of the same holdings. The portfolio views that group by class (allocation, the month-by-month return of the financial holdings, commitments against the liquid reserve, a target allocation) read `classify` and nothing else.
- A holding whose name and report say nothing reads as `other` until the person says what it is; that is visible (`source: default`) rather than guessed.
- A new asset type, or a new kind of report from a connection, needs a line in `classify`; a new class needs the backend list, `frontend/src/lib/asset-classes.ts` and the locale keys.

## Enforced by

`backend/tests/test_asset_classification.py` (the order, a real portfolio's names, the Pluggy report, liquidity), `backend/tests/test_assets_api.py` (`test_class_indexer_and_rate_round_trip`), `backend/tests/test_mcp_asset_classification_tools.py`, and the ticker and type in `backend/tests/test_providers_pluggy.py`.
