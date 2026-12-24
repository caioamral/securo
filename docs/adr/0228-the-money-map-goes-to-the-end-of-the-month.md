# 0228. The Money Map goes to the end of the month and shows the way to Cash

- Status: Accepted
- Date: 2026-12-24
- Changes: ADR 0223, which showed only what already happened

## Context

ADR 0223 took the forecast out of the map because the old one held only registered bills and never reached the result above the drawing. Half-way through a month the result then reads as slack that the rent has not eaten yet. And whoever compares the map with the cash plan finds two results for the same month with nothing that says why.

## Decision

- **The month under way opens at its end**, with a switch back to "up to today". Any other range, and a selection of accounts, shows only what happened: a budget and the cash plan belong to a month and to no account in particular.
- **What goes through the accounts is the cash plan's forecast** (ADR 0079, 0080), not a second one: dated flows, what is left of the budgets and the pace of the last months. Card bills and people paying back are left out, since the map counts purchases on their day and only the person's own part.
- **What still goes on the cards is read by the map**, because the plan only knows it inside a bill: the installments and subscriptions to come, card bills registered as recurring, the card part of the budgets, and the pace of the purchases in categories with no budget.
- **A budget is never exceeded by its own forecast.** The plan expects a budget with no card part to be paid whole from the accounts, even after it was spent on a card. The map takes the card spending off it, and the difference is a line of the bridge.
- **Each forecast is filed as it will be once it happens**, in category, spending type and nature. What is left of a budget has no nature yet, so in that view it is a group of its own.
- **The bridge** goes from the map's result to the cash plan's, one line per reason. It is worked out row by row, and what no line explains is a line named "Unexplained", never folded into another.
- **Forecast is hatched**, as in the card bills (ADR 0148), and a node opened shows what already happened and what is forecast apart.

## Alternatives considered

- **Forecast from the map's own averages.** It would be a third forecast of the same month, and the bridge would have to explain that too.
- **Add the forecast to the existing answer always.** Every reader of the map, and every range, would pay for the cash plan.
- **Spread the rest of a budget over the natures it had before.** It would show as a habit something nobody has bought.

## Consequences

- The result at the end of the month moves from day to day with the forecast; the result up to today does not.
- The cash plan carries four fields it does not send (`card_undated`, `typical_income_lines`, and the origin of a dated flow), which only the map reads.
- A change to what the cash plan expects changes the map's forecast with it, and a new reason for the two to differ shows up as "Unexplained" until it gets its line.
