"""Card subscriptions, as a budget suggestion reads them (ADR 0108).

A subscription billed to a card every month used to weigh in the average like
any other spending: one that began last month was diluted over three, one that
ended kept weighing. Here the transactions the detection read a subscription
from leave the average, and its monthly price is added once.

Nothing is counted twice. A subscription is read only when:

- it is billing now (a stopped one stays history, in the average);
- none of the transactions it was read from is already taken out by another
  source (an installment, or a registered recurring transaction, linked or
  found by what it is), and no registered schedule on that card stands for the
  same brand;
- it has a category and a price in the viewer's currency.

A subscription that fails any of these adds nothing and takes nothing out.
Habits (frequent purchases of any amount) are never read here: they stay in
the average, as they are.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.schemas.forecast import CardRecurringKindEnum
from app.services.card_recurring_service import brand_key, detect_card_recurring
from app.services.fx_rate_service import convert_or_none


@dataclass
class MonthSubscriptions:
    amount: Decimal = Decimal("0")
    count: int = 0


@dataclass
class BudgetCardSubscriptions:
    by_category: dict[uuid.UUID, MonthSubscriptions] = field(default_factory=dict)
    # The transactions the counted subscriptions were read from.
    row_ids: set[uuid.UUID] = field(default_factory=set)


async def budget_card_subscriptions(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    month: date,
    currency: str,
    today: date,
    taken_ids: set[uuid.UUID],
    schedule_brands: set[tuple[uuid.UUID, str]],
) -> BudgetCardSubscriptions:
    """The active card subscriptions' price, by category, for ``month``.

    ``taken_ids`` are the transactions another source already takes out of the
    average; ``schedule_brands`` the (account, brand) pairs of the registered
    schedules.
    """
    out = BudgetCardSubscriptions()
    found = await detect_card_recurring(session, workspace_id, reference_date=today)
    items = [
        i
        for i in found.items
        if i.kind == CardRecurringKindEnum.SUBSCRIPTION and i.is_active and i.category_id and i.transaction_ids
    ]
    if not items:
        return out

    # Linked to a registered schedule, whatever the date: taken out already.
    linked = set(
        (
            await session.execute(
                select(Transaction.id).where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.id.in_({t for i in items for t in i.transaction_ids}),
                    Transaction.recurring_transaction_id.is_not(None),
                )
            )
        ).scalars()
    )
    blocked = taken_ids | linked
    first = month.replace(day=1)
    for item in items:
        category_id = item.category_id
        if category_id is None or blocked.intersection(item.transaction_ids):
            continue
        brands = {item.brand, *(brand_key(n) for n in item.merchant_names)}
        if any((item.account_id, b) in schedule_brands for b in brands):
            continue
        value: Optional[Decimal]
        value, _ = await convert_or_none(
            session, item.monthly_cost, item.currency, currency, first, allow_fetch=False
        )
        if value is None:
            continue
        entry = out.by_category.setdefault(category_id, MonthSubscriptions())
        entry.amount += value
        entry.count += 1
        out.row_ids.update(item.transaction_ids)
        # Two items never share a transaction, but a later one must not claim
        # what an earlier one did.
        blocked = blocked | set(item.transaction_ids)
    return out
