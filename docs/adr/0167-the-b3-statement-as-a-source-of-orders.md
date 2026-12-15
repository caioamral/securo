# 0167. The B3 statement as a source of orders

- Status: Accepted
- Date: 2026-12-14
- Builds on: [0139](0139-what-each-holding-paid-out.md)

## Context

Stocks and funds a broker connection reports arrive as a position, with no trades, so they have no average price, realised gain or return over the time held. The B3 investor area exports every movement since 2019, across brokers, as an .xlsx ("Extrato > Movimentação"). The asset importer already turns orders into a ledger, with a preview, undo and a fingerprint that keeps the same order from entering twice.

## Decision

- `app/services/b3_statement.py` reads that file into the importer's orders, with no new dependency (an .xlsx is a zip of XML). The preview route tells it by its first bytes; the CSV path is untouched and nothing is asked of the person.
- What becomes an order: settled trades ("Transferência - Liquidação", credit buys and debit sells), the shares of a bonus issue (a buy at no cost) and the auction of a fraction (a sell).
- Splits and reverse splits are not written as split orders, which a holding a bank syncs refuses (`split_not_allowed`). The trades before them are restated in today's units instead (quantity times the ratio, price divided by it), which gives the same position and the same average price. A split's ratio comes from the units credited against the units held; a reverse split's from the units held and the fraction the statement credits, accepted only when exactly one usual ratio (2 to 1000) rounds to it.
- A short table of codes the exchange renamed or converted one for one (`ALIASES`: VVAR3 and VIIA3 to BHIA3, CPLE6 to CPLE3) puts a position's history on the holding that has it today. Shares back from a stock loan, which settle with no price, take the price of the same day's sale of the same quantity, which leaves the cost where it was.
- What does not: payouts (ADR 0139 already reads them from the account credits, so counting them here would count them twice), position snapshots, transfers between brokers, and fixed income.
- A movement that changes units and cannot be read safely (an exercised subscription right, a ratio that fits no usual one) is reported by its row as `unsupported_movement`, never guessed.
- A subscription right (a ticker of four letters and a 1 or 2, such as OIBR1 or VULC1) is an instrument of its own, not a holding: granted, left to expire, assigned or sold, it is left out. Only an exercised one changes the share's units, and that one is reported.
- The destination is a wallet (asset group), chosen on the Import screen like for a CSV, not a bank account: orders belong to the holding of a ticker, whichever broker made them. `only_held` leaves out the tickers already sold in full.
- The assistant gets `propose_import_b3_statement` (`mcp_server/tools/b3_statement_proposals.py`): the file in `content_base64`, the importer's own dry run as the preview, and a write only with `apply=true` from an external client.
- The importer's holding lookup also takes a holding a bank connection reports with no price feed of its own (`manual` valuation, with a connection), so the trades land on the BTG or Mercado Pago position instead of opening a second one. That holding keeps the units the bank reports (`recompute_and_cache`).
- A ticker the price provider no longer knows (a company taken over or delisted) is created from its own ledger when the file states its currency, has no split for it and sells exactly as many units as it buys (`_closed_out_quotes` in `app/services/asset_import_service.py`): it is worth nothing now and exists for its cost, proceeds and realised result. It takes its last traded price as the price on record. A ticker still held, or one whose currency the file does not say, keeps needing the provider. This applies to the importer's CSV, where the currency is a column; the statement's orders carry none.

## Consequences

- No existing number changes. A holding gets an average price and a realised gain only when the person imports the file, after the preview.
- A code the exchange renamed and that is not in the table shows its sell as an oversell in the preview and is fixed by hand.
- Bonus shares have no cost here, so the average price is slightly lower than the broker's tax average.
