"""Whose part the Recorrentes screens read (ADR 0178, 0179).

Habits, subscriptions and installments are detected on the whole rows, once
per data version and shared with the cash plan, the budget and the month's
closing (ADR 0169). The scope is applied afterwards, to the answer a screen
gets, so none of those change: the detection is never run again for a scope,
and a workspace with nothing split pays nothing (the rows that have a part
that is someone else's are known from one cached set, and only those are
loaded, `own_share_service.fractions_for_ids`).

A subscription or a habit is read purchase by purchase (ADR 0233): its cost
takes the own fraction of its purchases by value, and a habit's months and
categories add up each purchase's own part. An item that nothing is left of in
the scope (wholly someone else's in "mine", wholly the person's in "others")
is left out. An installment purchase takes the fraction of its latest parcel.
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
from app.services.card_recurring_service import series_trend
from app.services.own_share_service import Scope

CENT = Decimal("0.01")
ZERO = Decimal("0")


def share_of(fraction: Decimal, scope: Scope) -> Decimal:
    """The multiplier a scope puts on something of this own fraction."""
    return own_share_service.scoped(Decimal("1"), fraction, scope)


def _q(value: Decimal | None, k: Decimal) -> Decimal | None:
    return None if value is None else (value * k).quantize(CENT)


def scale_card_item(item: CardRecurringItem, k: Decimal) -> CardRecurringItem:
    """The item's price and cost, all by the one multiplier of the group."""
    return item.model_copy(
        update={
            "last_amount": _q(item.last_amount, k),
            "monthly_cost": _q(item.monthly_cost, k),
            "annual_cost": _q(item.annual_cost, k),
            "previous_amount": _q(item.previous_amount, k),
        }
    )


def scope_habit(
    item: CardRecurringItem, fractions: dict[uuid.UUID, Decimal], scope: Scope, k: Decimal
) -> CardRecurringItem:
    """A habit is what was bought, so what happened (its last purchase, its
    months, its categories) is each purchase's own part; its cost takes ``k``."""
    mine = [
        (purchase, share_of(fractions.get(tx_id, Decimal("1")), scope))
        for tx_id, purchase in zip(item.transaction_ids, item.purchases, strict=True)
    ]
    left = [(purchase, share) for purchase, share in mine if share]
    months: dict[str, tuple[Decimal, int]] = {}
    categories: dict[uuid.UUID | None, Decimal] = {}
    for purchase, share in left:
        value = purchase.amount * share
        month = f"{purchase.date:%Y-%m}"
        total, count = months.get(month, (ZERO, 0))
        months[month] = (total + value, count + 1)
        for category_id, part in purchase.categories:
            categories[category_id] = categories.get(category_id, ZERO) + value * part
    series = [
        CardRecurringMonth(
            month=m.month,
            total=months.get(m.month, (ZERO, 0))[0].quantize(CENT),
            count=months.get(m.month, (ZERO, 0))[1],
        )
        for m in item.monthly_series
    ]
    last, share = left[-1]
    return scale_card_item(item, k).model_copy(
        update={
            "last_amount": (last.amount * share).quantize(CENT),
            "monthly_series": series,
            "trend_pct": series_trend(series) if series else None,
            "category_totals": [
                CardRecurringCategoryTotal(category_id=category_id, amount=amount.quantize(CENT))
                for category_id, amount in sorted(categories.items(), key=lambda kv: kv[1], reverse=True)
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
        own = own_share_service.weighted_fraction(item.transaction_ids, fractions, item.purchase_amounts)
        k = share_of(own, scope)
        if k == 0:
            continue
        if k == 1:
            items.append(item)
        elif item.kind == CardRecurringKindEnum.HABIT:
            items.append(scope_habit(item, fractions, scope, k))
        else:
            items.append(scale_card_item(item, k))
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
