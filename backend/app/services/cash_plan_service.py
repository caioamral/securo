"""The cash plan: the money in the accounts, day by day and month by month.

It answers "how much will I have to pay the bills?", so it starts from the
liquid accounts (checking, savings, wallet) and leaves card debt out of the
balance. A card reaches the accounts the way it does in real life: as its
bill, on the bill's due date. Each bill still to come is estimated from what
is already known about the card (ADR 0079):

- what the card already holds for that bill;
- the installments still to come that land on it;
- the card's active subscriptions charged before it closes;
- the card's typical spending outside installments and subscriptions, for
  the days of the cycle still ahead.

Around the bills come the dated flows of the accounts themselves (manual
recurring records and detected patterns, the paycheck included even when its
day moves) and the accounts' own typical spending, spread over the days.
"""

import calendar
import re
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.account import Account
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.forecast import (
    CardRecurringKindEnum,
    CashPlanBill,
    CashPlanDay,
    CashPlanEvent,
    CashPlanEventKind,
    CashPlanMonth,
    CashPlanResponse,
    FlowDirectionEnum,
    SubscriptionStatusEnum,
)
from app.services import account_service, recurring_detector_service
from app.services.card_recurring_service import brand_key, detect_card_recurring
from app.services.cashflow_forecast_service import (
    _FREQUENCY_TO_CADENCE,
    _LIQUID_ACCOUNT_TYPES,
    _date_matches_cadence,
    _matches_manual_rule,
    _semimonthly_payroll_duplicates,
    liquid_and_card_balances,
)
from app.services.credit_card_service import close_date_for_bill, compute_effective_date
from app.services.fx_rate_service import convert_or_none
from app.services.installment_overview_service import _installment, projected_installment_charges
from app.services.loan_schedule import add_months
from app.services.recurring_transaction_service import get_occurrences_in_range

TYPICAL_WINDOW_DAYS = 90
DETECTION_LOOKBACK_DAYS = 180
# A card with no close and due days is read as closing at the turn of the
# month and due on this day of the next one, and flagged as assumed.
ASSUMED_CLOSE_DAY = 1
ASSUMED_DUE_DAY = 10
# Paying a card bill from an account, or the payment arriving on the card:
# money moving between two of the person's own accounts, not spending.
_BILL_PAYMENT = re.compile(
    r"fatura|pagamento\s+(de\s+)?cart|pagto\s+cart|pagamento\s+recebido|inclus[aã]o\s+de\s+pagamento"
    r"|credit\s*card\s+payment|card\s+payment|payment\s+(thank|received)",
    re.IGNORECASE,
)
CENT = Decimal("0.01")
ZERO = Decimal("0")


def _is_bill_payment(name: Optional[str]) -> bool:
    return bool(name and _BILL_PAYMENT.search(name))


def _month_end(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _clamp(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


class _Card:
    def __init__(self, account: Account):
        self.account = account
        self.assumed = not (account.statement_close_day and account.payment_due_day)
        self.close_day: int = ASSUMED_CLOSE_DAY if self.assumed else (account.statement_close_day or ASSUMED_CLOSE_DAY)
        self.due_day: int = ASSUMED_DUE_DAY if self.assumed else (account.payment_due_day or ASSUMED_DUE_DAY)

    @property
    def name(self) -> str:
        return self.account.display_name or self.account.name

    def due_for(self, charged_on: date) -> date:
        return compute_effective_date(charged_on, self.close_day, self.due_day)

    def bill_of(self, tx: Transaction) -> date:
        """The due date of the bill a card row belongs to: the stored one when
        the card has cycle days (it honours bank bills and manual overrides),
        else the assumed cycle."""
        if not self.assumed and tx.effective_date:
            return tx.effective_date
        return self.due_for(tx.date)

    def close_of(self, due: date) -> date:
        return close_date_for_bill(due, self.close_day)


async def _in(session: AsyncSession, amount: Decimal, from_currency: str, currency: str, on: date) -> Optional[Decimal]:
    value, _ = await convert_or_none(session, amount, from_currency, currency, on, allow_fetch=False)
    return value


async def build_cash_plan(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    months: int = 6,
    reference_date: Optional[date] = None,
) -> CashPlanResponse:
    today = reference_date or app_today()
    month_start = today.replace(day=1)
    horizon_end = _month_end(add_months(month_start, months - 1))
    workspace = await session.get(Workspace, workspace_id)
    currency = workspace.default_currency if workspace else get_settings().default_currency

    accounts = await account_service.get_accounts(session, workspace_id)
    available, card_debt, unconverted = await liquid_and_card_balances(session, accounts, currency, today)
    liquid_ids = {a["id"] for a in accounts if a["type"] in _LIQUID_ACCOUNT_TYPES}
    card_ids = {a["id"] for a in accounts if a["type"] == "credit_card"}
    card_balances = {a["id"]: Decimal(str(a["current_balance"])) for a in accounts if a["id"] in card_ids}
    cards: dict[uuid.UUID, _Card] = {}
    if card_ids:
        for account in (await session.execute(select(Account).where(Account.id.in_(card_ids)))).scalars():
            cards[account.id] = _Card(account)

    events: list[CashPlanEvent] = []
    # Charges still to come on each card, by kind: (charged on, amount).
    card_charges: dict[uuid.UUID, dict[str, list[tuple[date, Decimal]]]] = defaultdict(
        lambda: {"installments": [], "subscriptions": []}
    )

    # 1. Manual recurring records. One on a card is part of that card's bill.
    rules = list(
        (
            await session.execute(
                select(RecurringTransaction).where(
                    RecurringTransaction.workspace_id == workspace_id,
                    RecurringTransaction.is_active.is_(True),
                )
            )
        ).scalars()
    )
    manual_rules: list[dict] = []
    monthly_income_days: dict[tuple[uuid.UUID, str], list[tuple[int, Decimal]]] = {}
    for rule in rules:
        direction = FlowDirectionEnum.INFLOW if rule.type == "credit" else FlowDirectionEnum.OUTFLOW
        amount = await _in(session, Decimal(str(rule.amount)), rule.currency, currency, today)
        name_key = (
            recurring_detector_service.normalize_merchant_name(rule.description).lower()
            if rule.description else ""
        )
        manual_rules.append(
            {
                "name_key": name_key,
                "direction": direction,
                "amount": amount,
                "cadence": _FREQUENCY_TO_CADENCE.get(rule.frequency),
                "account_id": rule.account_id,
                "category_id": rule.category_id,
            }
        )
        if amount is None:
            unconverted.add(rule.currency)
            continue
        intended_day = rule.day_of_month or rule.start_date.day
        if (
            direction == FlowDirectionEnum.INFLOW
            and rule.account_id is not None
            and name_key
            and rule.frequency == "monthly"
            and (rule.end_date is None or rule.end_date > today)
        ):
            monthly_income_days.setdefault((rule.account_id, name_key), []).append((intended_day, amount))
        card_id = rule.account_id if rule.account_id in cards else None
        future = get_occurrences_in_range(
            start=rule.next_occurrence,
            frequency=rule.frequency,
            end_date=rule.end_date,
            range_start=today + timedelta(days=1),
            range_end=horizon_end + timedelta(days=1),
            intended_day=intended_day,
            weekend_adjustment=rule.weekend_adjustment,
        )
        for day in future:
            if card_id is not None:
                card_charges[card_id]["subscriptions"].append((day, amount))
            else:
                events.append(
                    CashPlanEvent(
                        date=day,
                        name=rule.description or "",
                        kind=CashPlanEventKind.INCOME if direction == FlowDirectionEnum.INFLOW else CashPlanEventKind.RECURRING,
                        direction=direction,
                        amount=amount,
                    )
                )
        if card_id is None:
            # What already ran this month, for the agenda.
            for day in get_occurrences_in_range(
                start=rule.start_date,
                frequency=rule.frequency,
                end_date=rule.end_date,
                range_start=month_start,
                range_end=min(today, rule.next_occurrence - timedelta(days=1)) + timedelta(days=1),
                intended_day=intended_day,
                weekend_adjustment=rule.weekend_adjustment,
            ):
                events.append(
                    CashPlanEvent(
                        date=day,
                        name=rule.description or "",
                        kind=CashPlanEventKind.INCOME if direction == FlowDirectionEnum.INFLOW else CashPlanEventKind.RECURRING,
                        direction=direction,
                        amount=amount,
                        done=True,
                    )
                )

    # 2. Patterns detected on the accounts. Cards are left to their bills.
    manual_ids = {r.id for r in rules}
    detected = await recurring_detector_service.detect_recurring_patterns(
        session,
        workspace_id,
        min_occurrences=2,
        lookback_days=DETECTION_LOOKBACK_DAYS,
        reference_date=today,
        exclude_recurring_ids=manual_ids,
        account_ids=liquid_ids,
    )
    unconverted.update(detected.unconverted_currencies)
    duplicates = await _semimonthly_payroll_duplicates(session, workspace_id, detected.items, monthly_income_days)
    detected_outflow_keys: set[str] = set()
    detected_inflow_keys: set[str] = set()
    for item in detected.items:
        if item.direction == FlowDirectionEnum.INFLOW and item.normalized_key in duplicates:
            continue
        if any(_matches_manual_rule(item, rule) for rule in manual_rules):
            continue
        if _is_bill_payment(item.merchant_name):
            # Paying a card: the bill below stands for it.
            continue
        if item.status not in (SubscriptionStatusEnum.ACTIVE, SubscriptionStatusEnum.PENDING):
            continue
        key = recurring_detector_service.merchant_key(item.merchant_name)
        if item.direction == FlowDirectionEnum.OUTFLOW:
            detected_outflow_keys.add(key)
        else:
            detected_inflow_keys.add(key)
        kind = CashPlanEventKind.INCOME if item.direction == FlowDirectionEnum.INFLOW else CashPlanEventKind.RECURRING
        # A late one (its day moves, or it has not come yet) is expected tomorrow.
        late = item.next_expected_date <= today
        if late:
            events.append(
                CashPlanEvent(
                    date=today + timedelta(days=1), name=item.merchant_name, kind=kind,
                    direction=item.direction, amount=item.average_amount, estimated=True,
                )
            )
        estimated = item.status == SubscriptionStatusEnum.PENDING or late
        day = today + timedelta(days=2 if late else 1)
        while day <= horizon_end:
            if day >= item.next_expected_date and _date_matches_cadence(day, item.next_expected_date, item.cadence):
                events.append(
                    CashPlanEvent(
                        date=day, name=item.merchant_name, kind=kind,
                        direction=item.direction, amount=item.average_amount, estimated=estimated,
                    )
                )
            day += timedelta(days=1)
        if month_start <= item.last_seen_date <= today:
            events.append(
                CashPlanEvent(
                    date=item.last_seen_date, name=item.merchant_name, kind=kind,
                    direction=item.direction, amount=item.average_amount, done=True,
                )
            )

    # 3. The accounts' typical spending outside what has a date.
    reportable = recurring_detector_service.pnl_transaction_amounts(workspace_id)
    window_start = today - timedelta(days=TYPICAL_WINDOW_DAYS)
    history = (
        await session.execute(
            select(Transaction, reportable.c.amount)
            .join(reportable, reportable.c.transaction_id == Transaction.id)
            .where(
                and_(
                    Transaction.workspace_id == workspace_id,
                    Transaction.source != "opening_balance",
                    Transaction.date >= window_start,
                    Transaction.date < today,
                    Transaction.type == "debit",
                    Transaction.status == "posted",
                    Transaction.account_id.in_(liquid_ids or {uuid.uuid4()}),
                )
            )
        )
    ).all()
    spent = ZERO
    for tx, amount in history:
        name = tx.payee or tx.description
        if tx.recurring_transaction_id in manual_ids or _is_bill_payment(name):
            continue
        if recurring_detector_service.merchant_key(name) in detected_outflow_keys:
            continue
        value = await recurring_detector_service.amount_in_currency(session, tx, currency, Decimal(str(amount)))
        if value is None:
            unconverted.add(tx.currency)
            continue
        spent += value
    daily_typical = (spent / TYPICAL_WINDOW_DAYS).quantize(CENT)

    # What came in without a regular day (profit shares, freelance, rent that
    # moves): its daily average over the same window, so income that does not
    # repeat on a clean cadence is not left out while the spending is not.
    earned_rows = (
        await session.execute(
            select(Transaction, reportable.c.amount)
            .join(reportable, reportable.c.transaction_id == Transaction.id)
            .where(
                and_(
                    Transaction.workspace_id == workspace_id,
                    Transaction.source != "opening_balance",
                    Transaction.date >= window_start,
                    Transaction.date < today,
                    Transaction.type == "credit",
                    Transaction.status == "posted",
                    Transaction.account_id.in_(liquid_ids or {uuid.uuid4()}),
                )
            )
        )
    ).all()
    earned = ZERO
    for tx, amount in earned_rows:
        name = tx.payee or tx.description
        if tx.recurring_transaction_id in manual_ids:
            continue
        if recurring_detector_service.merchant_key(name) in detected_inflow_keys:
            continue
        value = await recurring_detector_service.amount_in_currency(session, tx, currency, Decimal(str(amount)))
        if value is None:
            unconverted.add(tx.currency)
            continue
        earned += value
    daily_income = (earned / TYPICAL_WINDOW_DAYS).quantize(CENT)

    # 4. The card bills.
    bills: list[CashPlanBill] = []
    if cards:
        for account_id, charged_on, row in await projected_installment_charges(session, workspace_id, today):
            if account_id in cards and charged_on <= horizon_end + timedelta(days=45):
                value = await recurring_detector_service.amount_in_currency(session, row, currency)
                if value is None:
                    unconverted.add(row.currency)
                    continue
                card_charges[account_id]["installments"].append((charged_on, value))

        subscription_brands: dict[uuid.UUID, set[str]] = defaultdict(set)
        recurring_on_cards = await detect_card_recurring(session, workspace_id, reference_date=today)
        for sub in recurring_on_cards.items:
            if sub.kind != CardRecurringKindEnum.SUBSCRIPTION or sub.account_id not in cards:
                continue
            subscription_brands[sub.account_id].add(sub.brand)
            if not sub.is_active:
                continue
            k = 1
            while (charged_on := add_months(sub.last_seen_date, k)) <= horizon_end + timedelta(days=45):
                if charged_on > today:
                    card_charges[sub.account_id]["subscriptions"].append((charged_on, sub.monthly_cost))
                k += 1

        card_rows = (
            await session.execute(
                select(Transaction, reportable.c.amount)
                .outerjoin(reportable, reportable.c.transaction_id == Transaction.id)
                .where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.account_id.in_(list(cards)),
                    Transaction.source != "opening_balance",
                    Transaction.is_ignored.is_(False),
                    Transaction.date >= min(window_start, add_months(month_start, -2)),
                )
            )
        ).all()
        posted: dict[tuple[uuid.UUID, date], Decimal] = defaultdict(Decimal)
        typical_spent: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
        for tx, amount in card_rows:
            name = tx.payee or tx.description
            if tx.type == "credit" and (amount is None or _is_bill_payment(name)):
                continue  # a payment to the card, or a transfer: not on the bill
            value = await recurring_detector_service.amount_in_currency(session, tx, currency)
            if value is None:
                unconverted.add(tx.currency)
                continue
            signed = value if tx.type == "debit" else -value
            card = cards[tx.account_id]
            posted[(tx.account_id, card.bill_of(tx))] += signed
            if (
                tx.type == "debit"
                and amount is not None
                and tx.status == "posted"
                and window_start <= tx.date < today
                and not (tx.total_installments or _installment(tx))
                and brand_key(name or "") not in subscription_brands[tx.account_id]
            ):
                typical_spent[tx.account_id] += value

        for account_id, card in cards.items():
            daily_card = typical_spent[account_id] / TYPICAL_WINDOW_DAYS
            debt = -card_balances.get(account_id, ZERO)
            debt_left = await _in(session, debt, card.account.currency, currency, today) if debt > 0 else ZERO
            due = _clamp(month_start.year, month_start.month, card.due_day)
            last_due = card.due_for(horizon_end)
            while due <= last_due:
                close = card.close_of(due)
                first_day = card.close_of(add_months(due, -1))
                held = posted.get((account_id, due), ZERO)
                done = due <= today
                if done or close <= today:
                    # Closed: what the card holds, as far as the debt still owed.
                    amount = held
                    if not done and debt_left is not None:
                        amount = min(held, max(debt_left, ZERO))
                        debt_left -= amount
                    parts = (ZERO, ZERO, ZERO)
                else:
                    days_left = max((close - max(today + timedelta(days=1), first_day)).days, 0)
                    parts = (
                        sum((v for d, v in card_charges[account_id]["installments"] if card.due_for(d) == due), ZERO),
                        sum((v for d, v in card_charges[account_id]["subscriptions"] if card.due_for(d) == due), ZERO),
                        daily_card * days_left,
                    )
                    amount = held + sum(parts, ZERO)
                bill = CashPlanBill(
                    account_id=account_id,
                    account_name=card.name,
                    due_date=due,
                    amount=amount.quantize(CENT),
                    posted=held.quantize(CENT),
                    installments=parts[0].quantize(CENT),
                    subscriptions=parts[1].quantize(CENT),
                    typical=parts[2].quantize(CENT),
                    estimated=not done and close > today,
                    cycle_assumed=card.assumed,
                )
                if bill.amount > 0 and due >= month_start:
                    bills.append(bill)
                    events.append(
                        CashPlanEvent(
                            date=due, name=card.name, kind=CashPlanEventKind.BILL,
                            direction=FlowDirectionEnum.OUTFLOW, amount=bill.amount,
                            estimated=bill.estimated, done=done, bill=bill,
                        )
                    )
                nxt = add_months(due, 1)
                due = _clamp(nxt.year, nxt.month, card.due_day)

    # 5. Day by day from tomorrow, from the money there today.
    future = [e for e in events if not e.done and today < e.date <= horizon_end]
    by_day: dict[date, list[CashPlanEvent]] = defaultdict(list)
    for e in future:
        by_day[e.date].append(e)
    balance = available
    lowest, lowest_date = available, today
    first_negative: Optional[date] = None if available >= 0 else today
    month_rows: dict[date, dict[str, Decimal]] = {}
    projected: dict[date, Decimal] = {}
    day = today + timedelta(days=1)
    while day <= horizon_end:
        row = month_rows.setdefault(day.replace(day=1), defaultdict(Decimal))
        for e in by_day.get(day, []):
            if e.direction == FlowDirectionEnum.INFLOW:
                balance += e.amount
                row["inflow"] += e.amount
            else:
                balance -= e.amount
                row["outflow"] += e.amount
                if e.kind == CashPlanEventKind.BILL:
                    row["bills"] += e.amount
        balance += daily_income - daily_typical
        row["inflow"] += daily_income
        row["typical_income"] += daily_income
        row["outflow"] += daily_typical
        row["typical"] += daily_typical
        projected[day] = balance
        if balance < lowest:
            lowest, lowest_date = balance, day
        if balance < 0 and first_negative is None:
            first_negative = day
        day += timedelta(days=1)

    month_list: list[CashPlanMonth] = []
    for n in range(months):
        m = add_months(month_start, n)
        row = month_rows.get(m, {})
        month_list.append(
            CashPlanMonth(
                month=m,
                inflow=Decimal(row.get("inflow", ZERO)).quantize(CENT),
                outflow=Decimal(row.get("outflow", ZERO)).quantize(CENT),
                bills=Decimal(row.get("bills", ZERO)).quantize(CENT),
                typical_spending=Decimal(row.get("typical", ZERO)).quantize(CENT),
                typical_income=Decimal(row.get("typical_income", ZERO)).quantize(CENT),
                balance=projected.get(_month_end(m), available).quantize(CENT),
                partial=n == 0,
            )
        )

    # The month so far, from the accounts' own history, ending on today's balance.
    actual: dict[date, Decimal] = defaultdict(Decimal)
    for account_id in liquid_ids:
        acc = next(a for a in accounts if a["id"] == account_id)
        series = await account_service.get_account_balance_history(
            session, account_id, workspace_id, date_from=month_start, date_to=today
        ) or []
        for point in series:
            value = await _in(session, Decimal(str(point["balance"])), acc["currency"], currency, today)
            if value is not None:
                actual[date.fromisoformat(point["date"])] += value
    offset = available - actual.get(today, available)
    days = [
        CashPlanDay(date=d, balance=(actual.get(d, ZERO) + offset).quantize(CENT), actual=True)
        for d in (month_start + timedelta(days=i) for i in range((today - month_start).days + 1))
    ] + [
        CashPlanDay(date=d, balance=v.quantize(CENT), actual=False)
        for d, v in sorted(projected.items())
        if d <= _month_end(today)
    ]

    agenda = sorted(
        (e for e in events if month_start <= e.date <= _month_end(today)),
        key=lambda e: (e.date, e.kind != CashPlanEventKind.INCOME, e.name),
    )
    return CashPlanResponse(
        workspace_id=workspace_id,
        currency=currency,
        today=today,
        available_now=available,
        card_debt=card_debt,
        end_of_month=projected.get(_month_end(today), available).quantize(CENT),
        lowest_balance=lowest.quantize(CENT),
        lowest_date=lowest_date,
        first_negative_date=first_negative,
        daily_typical_spending=daily_typical,
        daily_typical_income=daily_income,
        days=days,
        months=month_list,
        agenda=agenda,
        bills=sorted((b for b in bills if b.due_date > today), key=lambda b: b.due_date),
        cards_without_cycle=sorted(c.name for c in cards.values() if c.assumed),
        unconverted_currencies=sorted(unconverted),
    )
