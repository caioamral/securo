# 0144. The monthly return starts at the first reported value

- Status: Accepted, its single start for the whole portfolio superseded by [0222](0222-each-month-measures-the-holdings-with-a-value-in-it.md)
- Date: 2026-12-13
- Builds on: [0133](0133-the-portfolio-read-as-a-whole.md), [0142](0142-the-monthly-return-against-the-ipca-and-only-what-has-a-price.md)

## Context

A bank connection reports a holding's value from the day it is first synced. For a bond bought years before, it also gives the purchase date and price, which the sync stores as one value on the purchase date, so the cost basis is known. Between that date and the first sync there is nothing.

The performance series carries the last value forward. On real data, three bonds bought in 2021 and 2024 were first synced in December 2026: the Analysis tab's return month by month read 0% from January to August, small figures from September to November (only the payouts moved them), and +17.8% in December, which is the gain of up to five years landing on the day of the sync. Over the range that read as 146.9% of the CDI. None of it described the months shown.

The performance service already knew where this stops: `observation_boundary`, the first day every holding in the period has a value that is not that purchase-price seed, from which the risk statistics are measured. The return month by month did not use it.

## Decision

- **`observed_from` on the performance read.** `PortfolioPerformanceRead` returns the observation boundary, so a reader can tell the measured days from the flat ones.
- **The months before it are not measured.** When the boundary falls after the range's start, `build_monthly_returns` drops the series before it: those months have no return (null, shown as no row), not 0%. The response carries `observed_from`, and the screen says from when it measures and why.
- **The month it falls in is measured from that day**, marked with `measured_from` and partial. Its CDI is taken over the same days. The IPCA is monthly and cannot be cut, so that month is not compared with it.
- **The range's figures** (return, % of the CDI, months above) and the payouts' total count only the months measured.
- **No path is made up** between the purchase and the first sync: interpolating it would show a figure as measured that was not.

## Consequences

- The tab shows fewer months for a portfolio connected recently, and the ones it shows are real. They fill in as the months pass.
- The performance screen's own period return is unchanged: it still counts the gain from the purchase price, which is real, but over the whole period. Only the month-by-month read stops putting that gain in one month.
- MCP `get_portfolio_monthly_returns` returns `observed_from` and each month's `measured_from`.

## Amendment: the seed whose price changed

The boundary recognized the purchase-price seed only when its amount and date matched the holding's purchase price and date. A later sync can change those on the holding while the seed it wrote first stays as it was; on real data the seed then read as an observation, the boundary fell at the range's start and the months stayed at 0%. A synced value followed by more than 31 days with no value, before the first snapshot, is now a seed as well (`_SEED_GAP_DAYS` in `portfolio_performance_service`): snapshots come with every sync, so a month without one means the value was not a reading of the market. A connection that stopped syncing for over a month before its first steady run starts being measured later, which is the cautious side.
