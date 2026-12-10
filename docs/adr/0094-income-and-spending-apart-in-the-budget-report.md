# 0094. Income and spending apart in the budget report

- Status: Accepted
- Date: 2026-12-10
- Extends: [0089](0089-budget-report-without-projection.md)

## Context

ADR 0089 put every category of the month in one table with Budget, Actual, Left and %. Income sat among spending, and the words and colors were the spending ones: income past what was expected read as "Left" with a negative number, as if it were an overrun, when it is good news.

## Decision

- **The month is two tables**, `Table` in `frontend/src/components/reports/budget-report.tsx`: income (blue) first, spending (red) after, each with its own header carrying the totals of its lines. A side with no lines is not shown. Nothing changes in the API.
- **Income reads as income**: Expected, Received, To receive and %. Past the expectation it shows the surplus with a plus sign and "above expected", in blue, with the bar full; it is never red. What is still to come is shown as what is left to receive.
- **Spending keeps its words**: Budgeted, Actual, Left and %. Past the budget, or spending with none, is "over": Left negative in red, the bar full and red.
- The six-month view and the opened category are not changed.

## Consequences

- Income with no expectation shows no left and no percent; it only says what was received.
- A new side of the report needs its own words in every locale (`budgetReport.incomeTitle`, `colExpected`, `colReceived`, `colToReceive`, `aboveExpected`).

## Enforced by

`src/components/reports/budget-report.test.tsx` (the two tables and the surplus), `src/locales/i18n.test.ts`.
