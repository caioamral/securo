# 0085. Free to spend until the end of the month

- Status: Accepted
- Date: 2026-12-10
- Extends: [0079](0079-the-cash-plan-pays-cards-by-their-bills.md), [0080](0080-the-cash-plan-follows-the-budget.md)

## Context

The cash plan (ADR 0079, ADR 0080) answers "will the accounts hold until the month ends, and how low do they go". People opening the dashboard ask something shorter: *can I still spend, and how much?* The budget report (ADR 0081) answers a different question, what the month consumed against what was planned, by purchase date. Mixing the two would give one number two meanings.

## Decision

- **A dashboard card, "Free to spend"**, in Securo's default arrangement of the dashboard (`free-to-spend` in `frontend/src/lib/library.ts`, `frontend/src/components/free-to-spend-widget.tsx`). It needs the reports module, because its link opens the Cash tab of Reports (`/reports?tab=cash_plan`); without the module the dashboard leaves it out. A person who arranged the dashboard before adds it from the library.
- **One endpoint, `GET /api/forecast/free-to-spend`**, `app/services/free_to_spend_service.py` (`build_free_to_spend`). It calls `build_cash_plan` and reads its figures; it computes no second plan, so the card and the Cash tab cannot disagree.
- **The figure is cash, today to the last day of the month**: the money in the liquid accounts today, less the card bills that fall due after today and by the end of the month, less the recurring outflows from the accounts still to come that month, less the monthly reserve the goals ask for. A card bill counts in the month it falls due, not in the month of the purchase. Typical spending and the budget are not subtracted (they are what the free amount is for), and income still to come is not added: only money that is already there counts.
- **The reserve for goals** is the sum of `monthly_contribution` of the workspace's active goals that have a target date (`goal_service`), converted to the workspace currency. A goal with no date, paused, reached or past its date asks for nothing; with none, the line is absent. There is no separate "monthly savings target": goals stay the one concept.
- **Per day** is the free amount over the days left in the month, today included, and is omitted when the free amount is not positive. A negative amount reads "N short", in red.
- **Next cycle**: what the cards already hold on bills due next month (`bill.posted` of next month's bills) is shown on its own line, "reduces what is free in <month>", and never reduces this month's figure.
- **What left the accounts this month** (`spent_so_far`, the cash plan's `done_outflow`) is money out of the liquid accounts up to today: a card purchase counts when its bill is paid, and moves between the person's own accounts count for nothing. It is not the sum of the categories in the budget report, and the card says so ("Left the accounts this month").
- Like the other forecast routes it takes `current_workspace` (reading only) and stays closed to access tokens until `/api/forecast` is mapped in `access_token_scopes.py`.

## Consequences

- The card inherits the cash plan's limits: a card with no close and due days is billed on an assumed cycle, and an open bill is partly an estimate (marked `estimated` in the response).
- The figure and the Cash tab's "left at the end of the month" differ on purpose: the latter also subtracts typical spending and the budget, and adds income to come.
- A person with several liquid accounts sees the sum of them; a card bill paid from an account outside the workspace's liquid ones is still counted, as the cash plan counts it.
