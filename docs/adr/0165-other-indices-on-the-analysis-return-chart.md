# 0165. Other indices on the Analysis return chart

- Status: Accepted
- Date: 2026-12-14
- Builds on: [0025](0025-performance-benchmark-sources.md), [0164](0164-the-return-over-time-in-the-analysis-tab.md)

## Context

The Performance tab lets the person compare the portfolio with up to five indices, ETFs, stocks, crypto or custom benchmarks. The Analysis tab, which is taking over that screen (ADR 0163, ADR 0164), only had the CDI and the IPCA.

## Decision

Next to the CDI and IPCA switches the controls have an "Other index" picker: the same search (`GET /api/assets/benchmark-search`) and the workspace's custom benchmarks the Performance tab lists. What is picked is drawn on the return chart, from the same `GET /api/assets/performance` call, with its own colour and its return over the period beside the others. The CDI counts toward the same limit of five, so the picker takes four.

The picks are kept in the same browser storage as the Performance tab's (`readBenchmarkSelections`), so a choice made in one is seen in the other while both exist. The CDI is not stored as an extra: it has its own switch.

Creating, editing and deleting a custom benchmark stay where they are until the Performance tab goes; the Analysis picker only lists them.

## Consequences

- No number changes: the chart reads an existing route.
- The assistant's reads are unchanged; it never had other indices on this screen.
