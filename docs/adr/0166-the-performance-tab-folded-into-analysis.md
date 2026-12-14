# 0166. The Performance tab folded into Analysis

- Status: Accepted
- Date: 2026-12-14
- Builds on: [0163](0163-the-analysis-return-by-period-holdings-and-method.md), [0164](0164-the-return-over-time-in-the-analysis-tab.md), [0165](0165-other-indices-on-the-analysis-return-chart.md)

## Context

The Assets page had two screens that answered the same question, how the portfolio did against an index: Performance and Analysis. Analysis gained the periods, the choice of holdings, the time- or money-weighted method, the chart and the other indices (ADR 0163 to 0165). What Performance still had that Analysis did not were the saved views and the custom benchmarks' own management.

## Decision

- **Saved views** move to the holdings picker of Analysis (`frontend/src/components/portfolio-saved-views.tsx`). They are the same preference (`performance_views`, per workspace), so the views already saved are there. A view that named a whole wallet is read as the holdings that wallet holds; a view saved from Analysis names holdings.
- **Custom benchmarks** are created, edited and deleted from the "Other index" picker, with the same dialog and routes as before (`custom-benchmark-dialog.tsx`).
- **The Performance tab is removed.** `?tab=performance` opens Analysis (`?view=analysis`); the assistant's map of the Assets page lists `view=analysis` instead.
- Dropped with it, and not brought over: the wallet filter by asset group, dragging on the chart to measure a range, and the hint to import trades. The first two can come back if they are missed.

## Consequences

- No number changes and no backend route changes: the removed screen read the same routes.
- The saved views keep their storage, so nothing to migrate.
