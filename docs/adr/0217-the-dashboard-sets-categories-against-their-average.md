# 0217. The dashboard sets each category against its average of the six closed months

- Status: Accepted
- Date: 2026-12-22

## Context

The dashboard's "Evolução e maiores gastos" card listed the month's five largest categories, which the spending-by-category card already shows. Neither said whether a figure was usual: R$ 1,700 on maintenance reads the same whether the category usually takes 1,700 or 550.

## Decision

- The list leaves the card, which is now "Evolução" (id `trend`), and a new card, "Categorias contra a média" (`category-average`), takes its place. A saved layout with the old id `trend-top-spend` gets both, in its place (`SPLIT_WIDGETS` in `frontend/src/lib/library.ts`); once saved under the new ids, removing either sticks.
- The average is the budget's own base: `_closed_month_net_spending` in `budget_service.py`, extracted from the budget suggestions and used by both, so installments, recurring charges, own split shares and the accounting mode are read as the month set against it reads them. It is the net spending of the six closed months before the month shown, divided by the months analyzed.
- **An average needs spending in at least 3 of the 6 months.** Below that the category is listed apart, with how many months it had spending, and never carries a multiplier.
- **A category is marked unusual above 2× its average and by at least 100** (of the primary currency). The floor keeps a small category from shouting.
- `GET /api/dashboard/category-average` returns only the averages; the card reads the month's figures from the spending-by-category answer other cards already load. Adding fields to that route would have added the averages' queries to every card that asks for it.
- The average follows a collection's accounts, like the spending it is set against. Uncategorized spending has no usual amount and is left out.

## Consequences

- A workspace with less than six months of history divides by six all the same, as the budget suggestions do: a category with 3 or 4 months of data has a low average and is more easily marked.
- The card shows the 6 first of those with an average (the unusual ones first, then the largest) and the 3 largest without, and counts the rest.
- The new card costs one request of its own, asked after the main numbers; the trend card stops asking for the spending by category.
