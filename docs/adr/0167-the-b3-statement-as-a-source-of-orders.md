# 0167. The B3 statement as a source of orders

- Status: Accepted
- Date: 2026-12-14
- Builds on: [0139](0139-what-each-holding-paid-out.md)

## Context

Stocks and funds a broker connection reports arrive as a position, with no trades, so they have no average price, realised gain or return over the time held. The B3 investor area exports every movement since 2019, across brokers, as an .xlsx ("Extrato > Movimentação"). The asset importer already turns orders into a ledger, with a preview, undo and a fingerprint that keeps the same order from entering twice.

## Decision

- `app/services/b3_statement.py` reads that file into the importer's orders, with no new dependency (an .xlsx is a zip of XML). The preview route tells it by its first bytes; the CSV path is untouched and nothing is asked of the person.
- What becomes an order: settled trades ("Transferência - Liquidação", credit buys and debit sells), the shares of a bonus issue (a buy at no cost), the auction of a fraction (a sell), and a stock split, whose ratio comes from the units held the day before. Shares back from a stock loan, which settle with no price, take the price of the same day's sale of the same quantity, which leaves the cost where it was.
- What does not: payouts (ADR 0139 already reads them from the account credits, so counting them here would count them twice), position snapshots, transfers between brokers, and fixed income.
- A movement that changes units and cannot be read safely (a reverse split, a subscription right, an assignment of rights) is reported by its row as `unsupported_movement`, never guessed.
- The importer's holding lookup also takes a holding a bank connection reports with no price feed of its own (`manual` valuation, with a connection), so the trades land on the BTG or Mercado Pago position instead of opening a second one. That holding keeps the units the bank reports (`recompute_and_cache`).

## Consequences

- No existing number changes. A holding gets an average price and a realised gain only when the person imports the file, after the preview.
- A ticker renamed by the exchange (VVAR3 to VIIA3) is not followed: its sell shows as an oversell in the preview and is fixed by hand.
- Bonus shares have no cost here, so the average price is slightly lower than the broker's tax average.
- The assistant has no tool for this: the order importer is not in the MCP today and the file is not something it holds.
