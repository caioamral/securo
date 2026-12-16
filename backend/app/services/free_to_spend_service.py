"""What is free to spend until the end of the month (ADR 0085).

Cash basis, built from the cash plan so the two never disagree: the money in
the liquid accounts today, less the card bills that fall due before the month
ends, the recurring outflows from the accounts still to come, and what the
active goals with a date ask to be set aside this month. A card bill counts in
the month it falls due, not in the month of the purchase; what the cards
already hold on bills due next month is reported apart, for next month.

Typical spending and the budget are not subtracted: they are what the free
amount is for. Income still to come is not added: only money already there. It
is listed apart (`incoming`, with `free_with_incoming`) so a negative figure can
be read next to what is expected to arrive before the month ends.

What was spent so far this month (`spent_so_far`) is spending only: the card
bills paid and the categories that spend. What was paid into an asset (a
consortium, a property's installments) is `committed_so_far`, apart; money
moved to investments or between one's own accounts is in neither.
"""
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.schemas.forecast import CashPlanEventKind, FlowDirectionEnum
from app.schemas.free_to_spend import (
    FreeToSpendAwaiting,
    FreeToSpendBill,
    FreeToSpendCommitment,
    FreeToSpendGoal,
    FreeToSpendIncoming,
    FreeToSpendResponse,
)
from app.services import cash_plan_service, goal_service
from app.services.fx_rate_service import convert_or_none
from app.services.loan_schedule import add_months

CENT = Decimal("0.01")
ZERO = Decimal("0")


def _month_end(day: date) -> date:
    return add_months(day.replace(day=1), 1) - timedelta(days=1)


async def _goal_reserves(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    currency: str,
    today: date,
) -> tuple[list[FreeToSpendGoal], set[str]]:
    """Each active goal with a date asks for its monthly contribution; a goal with
    no date, one already reached or one past its date asks for nothing."""
    unconverted: set[str] = set()
    out: list[FreeToSpendGoal] = []
    for goal in await goal_service.get_goals(session, workspace_id, user_id, status="active"):
        if not goal.monthly_contribution or goal.monthly_contribution <= 0:
            continue
        amount = Decimal(str(goal.monthly_contribution))
        if goal.currency != currency:
            converted, _ = await convert_or_none(session, amount, goal.currency, currency, today)
            if converted is None:
                unconverted.add(goal.currency)
                continue
            amount = converted
        out.append(FreeToSpendGoal(goal_id=goal.id, name=goal.name, amount=amount.quantize(CENT)))
    return out, unconverted


async def build_free_to_spend(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    reference_date: Optional[date] = None,
) -> FreeToSpendResponse:
    today = reference_date or app_today()
    month_end = _month_end(today)
    next_month = add_months(today.replace(day=1), 1)
    next_month_end = _month_end(next_month)

    # Two months: the second holds the bills that fall due next month.
    plan = await cash_plan_service.build_cash_plan(session, workspace_id, months=2, reference_date=today)

    bills = [
        FreeToSpendBill(
            account_id=b.account_id,
            account_name=b.account_name,
            due_date=b.due_date,
            amount=b.amount,
            estimated=b.estimated,
        )
        for b in plan.bills
        if today < b.due_date <= month_end
    ]
    bills_total = sum((b.amount for b in bills), ZERO)

    commitments = [
        FreeToSpendCommitment(name=e.name, date=e.date, amount=e.amount)
        for e in plan.agenda
        if e.kind == CashPlanEventKind.RECURRING
        and e.direction == FlowDirectionEnum.OUTFLOW
        and not e.done
        and today < e.date <= month_end
    ]
    commitments_total = sum((c.amount for c in commitments), ZERO)

    # Dated income not yet received: shown beside the figure, never inside it.
    incoming = [
        FreeToSpendIncoming(name=e.name, date=e.date, amount=e.amount)
        for e in plan.agenda
        if e.kind == CashPlanEventKind.INCOME
        and e.direction == FlowDirectionEnum.INFLOW
        and not e.done
        and not e.estimated
        and today < e.date <= month_end
    ]
    incoming_total = sum((i.amount for i in incoming), ZERO)

    goals, goal_unconverted = await _goal_reserves(session, workspace_id, user_id, plan.currency, today)
    goals_total = sum((g.amount for g in goals), ZERO)

    free = (plan.available_now - bills_total - commitments_total - goals_total).quantize(CENT)
    days_left = (month_end - today).days + 1
    per_day = (free / days_left).quantize(CENT) if free > 0 else None

    current = next((m for m in plan.months if m.month == today.replace(day=1)), None)
    next_cycle = sum(
        (b.posted for b in plan.bills if month_end < b.due_date <= next_month_end),
        ZERO,
    )

    return FreeToSpendResponse(
        workspace_id=workspace_id,
        currency=plan.currency,
        today=today,
        month_end=month_end,
        days_left=days_left,
        available_now=plan.available_now.quantize(CENT),
        bills=bills,
        bills_total=bills_total.quantize(CENT),
        commitments=commitments,
        commitments_total=commitments_total.quantize(CENT),
        goals=goals,
        goals_total=goals_total.quantize(CENT),
        free=free,
        incoming=incoming,
        incoming_total=incoming_total.quantize(CENT),
        free_with_incoming=(free + incoming_total).quantize(CENT) if incoming else None,
        awaiting=[FreeToSpendAwaiting(name=r.name, amount=r.amount) for r in plan.receivables_without_date],
        per_day=per_day,
        spent_so_far=(current.done_spending if current else ZERO).quantize(CENT),
        committed_so_far=(current.done_committed if current else ZERO).quantize(CENT),
        next_cycle_card=next_cycle.quantize(CENT),
        next_month=next_month,
        unconverted_currencies=sorted(set(plan.unconverted_currencies) | goal_unconverted),
    )
