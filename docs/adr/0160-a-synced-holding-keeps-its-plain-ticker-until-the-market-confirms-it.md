# 0160. A synced holding keeps its plain ticker until the market confirms it

- Status: Accepted
- Date: 2026-12-14
- Extends: [0154](0154-synced-holdings-priced-by-a-market-ticker.md), [0132](0132-what-a-holding-is-derived-and-overridden.md)

## Context

ADR 0154 (from the original Securo) stores a quotable holding's ticker only after a live quote confirms it, as the Yahoo symbol (`PSSA3.SA`). This fork shows the broker's plain code (`PSSA3`) from the first sync, because the asset class, the payouts matched by ticker (ADR 0139) and the broker files read it. The two could not both hold, so the automatic B3 price was left off after the merge with the original.

## Decision

- `HoldingData.ticker` stays the broker's plain code; a new `HoldingData.quote_symbol` carries the market symbol (`PSSA3.SA`) for a position the payload clearly describes as B3-listed in BRL, and `ticker_quotable` is true then.
- The sync stores the plain code on the asset at once. `_QuotableTickerLinker` links it only while the asset's ticker is empty or still that plain code and the holding is not market-priced; a live quote that confirms the symbol and the currency makes the ticker the market symbol and the holding `market_price`. A failed lookup keeps the plain code and the provider's valuation, and the next sync tries again.
- Any other ticker, including the symbol an unlinked holding keeps as a label, is never replaced by the sync (`link_market_ticker(..., replacing=)`), as in ADR 0154.

## Consequences

- A holding priced from the market has `ticker` = `PSSA3.SA`; the payout matcher already reads it without the exchange suffix.
- Everything else of ADR 0154 stands.
