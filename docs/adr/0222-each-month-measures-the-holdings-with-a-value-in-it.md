# 0222. Each month measures the holdings with a value in it

- Status: Accepted
- Date: 2026-12-23
- Supersedes: the single start for the whole portfolio of [0144](0144-the-monthly-return-starts-at-the-first-reported-value.md)

## Context

ADR 0144 stopped the return from reading a purchase price as if it were a value: a bond bought years ago and first synced this month put all its gain on the day of the sync. It did so with one start for the whole portfolio, the first day every holding had a reported value. One holding synced late was then enough to hide every earlier month, including those where most of the portfolio had good values.

The Performance tab's return of the period still counted the gain from the old purchase price to the first value, so the two screens could disagree.

## Decision

- **Each holding is measured from its first real value**, from the bank, the market or the person. The purchase price a sync stores is not one. The series starts on the first day any holding is measured.
- **A holding joins with the value it has that day, as money put in.** Joining is never a gain or a loss, for the time-weighted and the money-weighted return. What moved it before (trades, payouts, the gain since the purchase) is not counted.
- **A purchase shown within a week is measured from the purchase** (`_SHOWN_WITHIN`), so a day's gain or a commission is not lost. So is a holding worth what was paid into it (`valuation_method` "contributions").
- **Each month says its coverage**: the value of what it measured over the value of all that was held, averaged by day, with what is not measured counted at cost. It lists what was left out, with the day of its first value, or none for a holding sold without ever having one. The period shows its lowest month.
- **There is no minimum.** A month with little covered is shown with its coverage, and the person judges it.
- **When nothing in the portfolio was ever valued**, the return is still read from the trades, with coverage zero, and the monthly table shows no month.
- The Performance and Analysis tabs and the MCP tools read the same series.

## Alternatives considered

- **Hiding months under a set coverage.** Any threshold is arbitrary, and it hides the months again without saying so.
- **Estimating the missing values** along a line or a contracted rate. ADR 0144 refused values nobody reported, and that still holds.

## Consequences

- Months before the last sync come back, each with the part of the portfolio it speaks for.
- The Performance tab's return of a period no longer includes the gain between an old purchase price and the first value. It goes down when that gain was large; the gain itself still shows on the holding.
- Months with different coverage are not strictly comparable. The coverage is on the screen for that reason.
- Filling a holding's price history (ADR 0211) raises the coverage of past months.
- Nothing stored changes and no query is added: it is worked out from values already loaded.

## Enforced by

`backend/tests/test_portfolio_performance_service.py`, `backend/tests/test_portfolio_analysis.py` (`test_each_month_reads_the_holdings_with_a_value_in_it`, `test_a_sold_holding_without_values_never_reaches_the_return`), `backend/tests/test_mcp_portfolio_tools.py` (`test_the_returns_say_how_much_of_the_portfolio_they_read`) and `frontend/src/components/portfolio-analysis.test.tsx`.
