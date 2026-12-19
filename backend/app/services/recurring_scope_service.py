"""Whose part the Recorrentes screens read (ADR 0178, 0179).

Habits, subscriptions and installments are detected on the whole rows, once
per data version and shared with the cash plan, the budget and the month's
closing (ADR 0169). The scope is applied afterwards, to the answer a screen
gets, so none of those change: the detection is never run again for a scope,
and a workspace with nothing split pays nothing (the rows that have a part
that is someone else's are known from one cached set, and only those are
loaded, `own_share_service.fractions_for_ids`).

A group of rows read as one item (a subscription, a habit, an installment
purchase) takes the average own fraction of its rows, so a purchase split the
same way on every charge keeps its split exactly. An item that nothing is left
of in the scope (wholly someone else's in "mine", wholly the person's in
"others") is left out.
"""
import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.forecast import (
    CardRecurringCategoryTotal,
    CardRecurringItem,
    CardRecurringMonth,
    CardRecurringResponse,
    CardRecurringKindEnum,
)
from app.schemas.installments import InstallmentOverviewResponse, InstallmentPurchase
from app.services import own_share_service
from app.services.own_share_service import Scope

CENT = Decimal("0.01")
ZERO = Decimal("0")


def share_of(fraction: Decimal, scope: Scope) -> Decimal:
    """The multiplier a scope puts on something of this own fraction."""
    return own_share_service.scoped(Decimal("1"), fraction, scope)


def _q(value: Decimal | None, k: Decimal) -> Decimal | None:
    return None if value is None else (value * k).quantize(CENT)


def scale_card_item(item: CardRecurringItem, k: Decimal) -> CardRecurringItem:
    return item.model_copy(
        update={
            "last_amount": _q(item.last_amount, k),
            "monthly_cost": _q(item.monthly_cost, k),
            "annual_cost": _q(item.annual_cost, k),
            "previous_amount": _q(item.previous_amount, k),
            "monthly_series": [
                CardRecurringMonth(month=m.month, total=(m.total * k).quantize(CENT), count=m.count) for m in item.monthly_series
            ],
            "category_totals": [
                CardRecurringCategoryTotal(category_id=c.category_id, amount=(c.amount * k).quantize(CENT))
                for c in item.category_totals
            ],
        }
    )


async def scope_card_recurring(
    session: AsyncSession, workspace_id: uuid.UUID, found: CardRecurringResponse, scope: Scope
) -> CardRecurringResponse:
    """The habits and subscriptions for a scope. "all" is the detection as is."""
    if scope == "all":
        return found
    fractions = await own_share_service.fractions_for_ids(
        session, workspace_id, (i for item in found.items for i in item.transaction_ids)
    )
    items: list[CardRecurringItem] = []
    for item in found.items:
        k = share_of(own_share_service.average_fraction(item.transaction_ids, fractions), scope)
        if k == 0:
            continue
        items.append(item if k == 1 else scale_card_item(item, k))
    active_subscriptions = [i for i in items if i.kind == CardRecurringKindEnum.SUBSCRIPTION and i.is_active]
    return found.model_copy(
        update={
            "items": items,
            "active_subscriptions_monthly": sum((i.monthly_cost for i in active_subscriptions), ZERO),
            "active_subscriptions_annual": sum((i.annual_cost for i in active_subscriptions), ZERO),
            "habits_annual": sum((i.annual_cost for i in items if i.kind == CardRecurringKindEnum.HABIT), ZERO),
        }
    )


async def scope_charges(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    charges: list,
    scope: Scope,
) -> list:
    """The purchases behind one item, each by its own part: ``charges`` are
    (transaction, value) pairs; a purchase nothing is left of is dropped."""
    if scope == "all":
        return charges
    fractions = await own_share_service.fractions_for_ids(session, workspace_id, (tx.id for tx, _ in charges))
    out = []
    for tx, value in charges:
        k = share_of(fractions.get(tx.id, Decimal("1")), scope)
        if k != 0:
            out.append((tx, (value * k).quantize(CENT)))
    return out


def scale_purchase(p: InstallmentPurchase, k: Decimal) -> InstallmentPurchase:
    return p.model_copy(
        update={
            "installment_amount": _q(p.installment_amount, k),
            "remaining_amount": _q(p.remaining_amount, k),
            "monthly_amount": _q(p.monthly_amount, k),
            "uncharged_amount": _q(p.uncharged_amount, k),
            "due_next_month": _q(p.due_next_month, k),
            "committed": {m: v * k for m, v in p.committed.items()},
        }
    )


async def scope_installments(
    session: AsyncSession, workspace_id: uuid.UUID, found: InstallmentOverviewResponse, scope: Scope
) -> InstallmentOverviewResponse:
    """The installment purchases for a scope. A purchase takes the split of
    its latest installment. Loans are the person's own debt: they stay in
    "all" and "mine" and are not someone else's."""
    from app.services.installment_overview_service import _by_category

    if scope == "all":
        return found
    fractions = await own_share_service.fractions_for_ids(
        session, workspace_id, (p.source_id for p in found.purchases if p.source_id)
    )
    purchases: list[InstallmentPurchase] = []
    for p in found.purchases:
        k = share_of(fractions.get(p.source_id, Decimal("1")) if p.source_id else Decimal("1"), scope)
        if k == 0:
            continue
        purchases.append(p if k == 1 else scale_purchase(p, k))
    committed = {c.month: ZERO for c in found.committed_by_month}
    for p in purchases:
        for month, value in p.committed.items():
            if month in committed:
                committed[month] += value
    return found.model_copy(
        update={
            "purchases": purchases,
            "committed_by_month": [
                found.committed_by_month[i].model_copy(update={"amount": committed[c.month].quantize(CENT)})
                for i, c in enumerate(found.committed_by_month)
            ],
            "by_category": _by_category(purchases),
            "remaining_total": sum((p.remaining_amount or ZERO for p in purchases), ZERO),
            "loans": [] if scope == "others" else found.loans,
        }
    )
