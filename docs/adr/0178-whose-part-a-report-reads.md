# 0178. Whose part a report reads: mine, all or the others'

- Status: Accepted
- Date: 2026-12-15

Builds on ADR 0173 (the planning screens read the person's own part).

## Context

Since ADR 0173 Income × Consumption counts only the person's own part of a row. Someone who pays on a card for a partner or a company still needs to see the other side: what was advanced for others, and what the account looks like with everything in it. Reading only "mine" hides it; reading the whole row mixes what others paid back into income and consumption.

## Decision

- A report that reads rows part by part takes `scope`: `mine` (the person's own part, the default and what every screen read before), `all` (the whole row) or `others` (what is someone else's). `own_share_service.scoped(value, fraction, scope)` is the one place that applies it; `budget_report_service._done` takes the scope, so the screens that share it (Income × Consumption, Budget vs. actual, the month's closing, Debts) keep reading `mine` unless they ask.
- The control is the same everywhere (`components/reports/scope-select.tsx`: "Só meu", "Tudo", "Só dos outros") and the default is "Só meu".
- **Income × Consumption**: `GET /api/forecast/income-consumption?scope=`, in the response as `scope`, kept apart in the view cache by scope. In `all` the savings rate mixes what others paid back, and the screen says so. In `others` there is no income (what others paid back is no income of the person's) and nothing is set aside (`saved` is zero); what is shown is what was advanced for them. The cards' bills still to pay (`bridge`) are cash and do not change with the scope.
- **Demonstrativo** (the category statement): `GET /api/reports/category-statement?scope=`, `scope` in the response, the control above the table in `IncomeExpenseStatement.tsx`. Its totals come from SQL, gross minus offsets (splits with people, settled credits, reimbursements, the shared spending of other workspaces), so `mine` is the same as before, `all` skips the offsets (and the rows sit in the section of their whole net) and `others` is the whole less the person's part, always as expenses. A report limited to some accounts keeps ignoring the offsets, so the scope changes nothing there.
- The assistant: `get_income_consumption` and `get_category_statement` take `scope`.
- Left out for now: Mapa do dinheiro, whose Sankey would become more confusing with a third reading; it is in the backlog.

## Consequences

- The default does not change: the numbers of every screen stay as they were until the person picks another scope.
- Money in the cash screens (Caixa, Livre para gastar, Fluxo de caixa) keeps its whole value and has no scope.
