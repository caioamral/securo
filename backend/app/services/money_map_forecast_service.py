"""What the Money Map still expects in the month under way, and the way from
its result to the cash plan's (ADR 0228).

What goes through the accounts is what the cash plan expects (ADR 0079,
0080): the dated flows, what is left of the budget and the pace of the last
months, less the card bills, whose purchases the map counts on their own day.
What goes on a card is read here, since the plan only knows it as a bill:
the installments and subscriptions still to come, the card part of the budget
and the pace of the purchases outside it. The pace leaves out every category
with a budget, and a budget with no card part is taken as spent by what was
bought on a card in it, so nothing is expected twice.

With the people in it (ADR 0230) the map also expects what they pay on their
day, as the plan does, and their part of what still falls on the cards; the
bridge then has nothing of theirs left to explain.
"""
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.schemas.forecast import (
    CardRecurringKindEnum,
    CashPlanCategoryAmount,
    CashPlanEventKind,
    CashPlanMonth,
    CashPlanResponse,
    FlowDirectionEnum,
)
from app.schemas.money_map import (
    MoneyMapBridgeKey,
    MoneyMapBridgeLine,
    MoneyMapForecastKind,
    MoneyMapGroup,
    MoneyMapNature,
)
from app.services import own_share_service, recurring_detector_service
from app.services._query_filters import without_payload
from app.services.budget_report_service import _period, done_parts
from app.services.card_recurring_service import brand_key, detect_card_recurring
from app.services.cash_plan_service import (
    TYPICAL_WINDOW_DAYS,
    _Card,
    _in,
    _is_bill_payment,
    _month_end,
    _payee_names,
    _shown_name,
    build_cash_plan,
    month_inputs,
    projected_card_installments,
    zeroed_by_month,
)
from app.services.income_consumption_service import _clean_description, _is_installment, _items
from app.services.loan_schedule import add_months
from app.services.money_map_service import (
    CENT,
    PEOPLE,
    ZERO,
    _account_ids,
    _card_natures,
    _Map,
    _moved,
    _Part,
    people_parts,
    shared_out,
)
from app.services.recurring_transaction_service import get_occurrences_in_range

# The horizon the dashboard's cards read, so the plan is worked out once (ADR 0169).
PLAN_MONTHS = 2
_BRIDGE_ORDER: tuple[MoneyMapBridgeKey, ...] = (
    "card_purchases", "card_bills", "budget_on_card", "withdrawals", "contributions", "moved", "people", "other_month",
    "own_accounts",
)

# The groups in the map's result.
_RESULT = PEOPLE | {"income", "expenses"}


@dataclass
class Ahead:
    parts: list[_Part]
    cash_result: Decimal
    # What each reason adds to the map's result on the way to the cash plan's.
    steps: dict[MoneyMapBridgeKey, Decimal]
    unconverted: list[str] = field(default_factory=list)

    def bridge(self, result: Decimal) -> list[MoneyMapBridgeLine]:
        """The steps that are not zero and, last, what none of them explains:
        said as such, never folded into another."""
        lines = [
            MoneyMapBridgeLine(
                key=key, amount=amount, forecast=self._cards_ahead() if key == "card_purchases" else ZERO
            )
            for key in _BRIDGE_ORDER
            if (amount := self.steps.get(key, ZERO).quantize(CENT))
        ]
        left = self.cash_result - result - sum((line.amount for line in lines), ZERO)
        return [*lines, MoneyMapBridgeLine(key="other", amount=left)] if left else lines

    def _cards_ahead(self) -> Decimal:
        return -sum(
            (part.signed for part in self.parts if part.on_card and part.group in _RESULT), ZERO
        ).quantize(CENT)


@dataclass
class _Flags:
    transfer: bool
    saved: bool
    two_sided: bool
    ignored: bool
    name: str


class _Filing:
    """Files what is to come on the side of the map its category is on."""

    def __init__(
        self, found: _Map, flags: dict[uuid.UUID, _Flags], end: date,
        person_of: Optional[dict[uuid.UUID, uuid.UUID]] = None,
    ):
        self.rules = found.rules
        self.flags = flags
        self.end = end
        # Each group member's person; None when the map leaves the people out.
        self.person_of = person_of
        self.parts: list[_Part] = []

    def group(self, category_id: Optional[uuid.UUID], signed: Decimal, into_asset: bool) -> Optional[MoneyMapGroup]:
        """None for a move between own accounts, which is on no side."""
        inward = signed > 0
        flags = self.flags.get(category_id) if category_id else None
        if flags is not None and flags.ignored:
            return None
        transfer = flags is not None and flags.transfer
        if into_asset or (transfer and flags.saved):  # an asset wins over the category (ADR 0233)
            return "withdrawals" if inward else "contributions"
        if transfer:
            if flags.two_sided:
                return "moved_in" if inward else "moved_out"
            return None
        if category_id is None or category_id in self.rules.two_sided or category_id not in self.rules.seen:
            return "income" if inward else "expenses"
        return "income" if category_id in self.rules.income else "expenses"

    def add(
        self,
        kind: MoneyMapForecastKind,
        category_id: Optional[uuid.UUID],
        signed: Decimal,
        *,
        nature: MoneyMapNature = "one_off",
        name: Optional[str] = None,
        on: Optional[date] = None,
        on_card: bool = False,
        into_asset: bool = False,
    ) -> bool:
        """Whether it is on the map."""
        group = self.group(category_id, signed, into_asset)
        if group is None:
            return False
        part = _Part(
            None, None, group, category_id, on or self.end, abs(signed), self.rules.spending_type.get(category_id),
            on_card=on_card, ahead=kind, name=name, nature=nature, undated=on is None,
        )
        if part.signed != signed:
            part.amount = -part.amount  # a refund still to come, on its category's side
        self.parts.append(part)
        return True

    def add_others(
        self, kind: MoneyMapForecastKind, category_id: Optional[uuid.UUID], signed: Decimal,
        shares: list[own_share_service.OthersShare], name: Optional[str], on: date,
    ) -> None:
        """The part of a card charge to come that is other people's."""
        if self.person_of is None:
            return
        for share, value in shared_out(signed, shares):
            self.parts.append(
                _Part(
                    None, None, "advanced", category_id, on, -value, on_card=True, ahead=kind, name=name,
                    person=share.person,
                )
            )


async def read_ahead(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, found: _Map, today: date, people: bool = False
) -> Ahead:
    """``people``: ``found`` has the others' parts in it, so what is to come has too."""
    unconverted: set[str] = set()
    tomorrow, end = today + timedelta(days=1), _month_end(today)
    plan = await build_cash_plan(session, workspace_id, months=PLAN_MONTHS, reference_date=today)
    month = plan.months[0]
    liquid_ids, card_ids = await _account_ids(session, workspace_id)
    flags = {
        category_id: _Flags(*rest)
        for category_id, *rest in (
            await session.execute(
                select(
                    Category.id, Category.treat_as_transfer, Category.counts_as_saved,
                    Category.separate_directions, Category.is_ignored,
                    Category.name,
                ).where(Category.workspace_id == workspace_id)
            )
        ).all()
    }
    rules = {
        rule.id: rule
        for rule in (
            await session.execute(
                select(RecurringTransaction).where(
                    RecurringTransaction.workspace_id == workspace_id, RecurringTransaction.is_active.is_(True)
                )
            )
        ).scalars()
    }
    person_of = (await own_share_service.people(session, workspace_id))[0] if people else None
    filing = _Filing(found, flags, end, person_of)
    steps: dict[MoneyMapBridgeKey, Decimal] = defaultdict(Decimal)

    booked = await _booked(session, workspace_id, currency, found, liquid_ids, card_ids, tomorrow, end, today, unconverted)
    if people:
        booked += await _booked_for_others(
            session, workspace_id, currency, liquid_ids, card_ids, tomorrow, end, today, unconverted
        )
    if card_ids:
        await _on_the_cards(
            session, workspace_id, currency, filing, plan, month, rules, card_ids, today, unconverted
        )
    on_cards: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    for part in found.parts + booked + filing.parts:
        if part.on_card and part.category_id and part.group == "expenses":
            on_cards[part.category_id] += part.amount
    _through_the_accounts(filing, plan, month, rules, on_cards, today, steps)
    parts = booked + filing.parts

    # From here on, only why the two results differ.
    for part in found.parts + parts:
        if part.group in _RESULT:
            steps["card_purchases"] -= part.signed if part.on_card else ZERO
        elif not part.on_card:
            key: MoneyMapBridgeKey = "moved"
            if part.group == "withdrawals":
                key = "withdrawals"
            elif part.group == "contributions":
                key = "contributions"
            steps[key] += part.signed
    await _what_moved(
        session, workspace_id, currency, found.parts + booked, flags, liquid_ids, card_ids, today, steps
    )
    return Ahead(parts, month.result, dict(steps), sorted(unconverted))


async def _booked(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, found: _Map, liquid_ids: set[uuid.UUID],
    card_ids: set[uuid.UUID], tomorrow: date, end: date, today: date, unconverted: set[str],
) -> list[_Part]:
    """The rows already there that count on a day still to come this month: a
    card purchase dated ahead, or one the person moved to a later day. On an
    account, a row whose own day has not come is one of the plan's flows."""
    if tomorrow > end:
        return []
    payee_names: Optional[dict[uuid.UUID, str]] = None
    filing = _Filing(found, {}, end)
    for uncategorized in (False, True):
        for tx, signed, on_card, category_id in await done_parts(
            session, workspace_id, currency, liquid_ids, card_ids, tomorrow, end, unconverted, as_of=end,
            uncategorized=uncategorized,
        ):
            if not on_card and tx.date > today:
                continue
            if payee_names is None:
                payee_names = await _payee_names(session, workspace_id)
            installment = _is_installment(tx, on_card)
            filing.add(
                "booked", category_id, signed, nature="installment" if installment else "one_off",
                name=_shown_name(tx, payee_names), on=_period(tx), on_card=on_card,
            )
            part = filing.parts[-1]
            part.transaction_id, part.account_id = tx.id, tx.account_id
            part.spending_type = tx.spending_type_override or part.spending_type
    moved = await _moved(session, workspace_id, currency, liquid_ids, card_ids, tomorrow, end, today, unconverted)
    for part in moved:
        part.ahead = "booked"
    return filing.parts + moved


async def _booked_for_others(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, liquid_ids: set[uuid.UUID],
    card_ids: set[uuid.UUID], tomorrow: date, end: date, today: date, unconverted: set[str],
) -> list[_Part]:
    """The others' part of the rows :func:`_booked` reads."""
    if tomorrow > end:
        return []
    parts = await people_parts(
        session, workspace_id, currency, liquid_ids, card_ids, tomorrow, tomorrow, end, end, unconverted
    )
    rows = {
        tx.id: tx for tx in (
            await session.execute(
                select(Transaction).options(without_payload())
                .where(Transaction.id.in_({part.transaction_id for part in parts}))
            )
        ).scalars()
    } if parts else {}
    payee_names = await _payee_names(session, workspace_id) if parts else {}
    out = []
    for part in parts:
        tx = rows[part.transaction_id] if part.transaction_id else None
        if tx is None or (not part.on_card and tx.date > today):
            continue
        part.ahead, part.name = "booked", _shown_name(tx, payee_names)
        out.append(part)
    return out


def _through_the_accounts(
    filing: _Filing, plan: CashPlanResponse, month: CashPlanMonth, rules: dict[uuid.UUID, RecurringTransaction],
    on_cards: dict[uuid.UUID, Decimal], today: date, steps: dict[MoneyMapBridgeKey, Decimal],
) -> None:
    """The cash plan's rest of the month, as it is: what it leaves out of the
    map (a bill, a person paying back, a move between own accounts) is a step
    of the bridge. ``on_cards`` is each category's card spending of the month."""
    for event in plan.agenda:
        if event.done or event.date <= today:
            continue
        signed = event.amount if event.direction == FlowDirectionEnum.INFLOW else -event.amount
        if event.kind == CashPlanEventKind.BILL or (signed < 0 and _is_bill_payment(event.name)):
            steps["card_bills"] += signed
        elif event.from_person:
            if filing.person_of is None or event.person_id is None:
                steps["people"] += signed
                continue
            filing.parts.append(
                _Part(
                    None, None, "paid_back", None, event.date, signed, ahead="dated", name=event.name,
                    person=filing.person_of.get(event.person_id, event.person_id),
                )
            )
        else:
            rule = rules.get(event.recurring_id) if event.recurring_id else None
            # As the row will be filed once it is done (ADR 0226).
            nature: MoneyMapNature = "recurring" if event.recurring_id else "one_off"
            if rule is not None and rule.loan_account_id:
                nature = "debt"
            if not filing.add(
                "dated", event.category_id, signed, nature=nature, name=event.name, on=event.date,
                into_asset=event.asset_id is not None,
            ):
                steps["own_accounts"] += signed
    card_planned = {
        uuid.UUID(line.key.split(":")[1]): line.card_planned for line in month.sheet
        if line.kind == "budget" and line.direction == FlowDirectionEnum.OUTFLOW
    }
    for line in month.budget_lines:
        left = line.remaining
        if left > 0 and line.direction == FlowDirectionEnum.OUTFLOW:
            # A budget with no card part is, to the plan, all paid from the
            # accounts; what was bought on a card in it is spent all the same.
            planned = card_planned.get(line.category_id, ZERO)
            left = max(left - max(on_cards.get(line.category_id, ZERO) - planned, ZERO), ZERO)
            steps["budget_on_card"] -= line.remaining - left
        if left > 0:
            signed = left if line.direction == FlowDirectionEnum.INFLOW else -left
            if not filing.add("budget", line.category_id, signed, nature="budget"):
                steps["own_accounts"] += signed
    for category_id, amount in _whole(month.typical_lines, month.typical_spending):
        filing.add("typical", category_id, -amount)
    for category_id, amount in _whole(month.typical_income_lines, month.typical_income):
        filing.add("typical", category_id, amount)


def _whole(lines: list[CashPlanCategoryAmount], total: Decimal) -> Iterable[tuple[Optional[uuid.UUID], Decimal]]:
    """The categories of an average, adding up to it: the cents their
    rounding leaves go to the largest."""
    amounts = [(line.category_id, line.amount) for line in lines]
    left = total - sum((amount for _, amount in amounts), ZERO)
    if left:
        first = amounts.pop(0) if amounts else (None, ZERO)
        amounts.insert(0, (first[0], first[1] + left))
    return [pair for pair in amounts if pair[1]]


def _shares_by_value(
    ids: Iterable[uuid.UUID], fractions: dict[uuid.UUID, Decimal],
    others: dict[uuid.UUID, list[own_share_service.OthersShare]], amounts: Iterable[Decimal],
) -> list[own_share_service.OthersShare]:
    """Whose the others' part of several charges read as one is."""
    parts: dict[Optional[uuid.UUID], Decimal] = defaultdict(Decimal)
    for tx_id, amount in zip(ids, amounts, strict=True):
        for share in others.get(tx_id, []):
            parts[share.person] += share.weight * (1 - fractions.get(tx_id, Decimal(1))) * amount
    total = sum(parts.values(), ZERO)
    return [
        own_share_service.OthersShare(person, value / total, False) for person, value in parts.items()
    ] if total else []


async def _on_the_cards(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, filing: _Filing, plan: CashPlanResponse,
    month: CashPlanMonth, rules: dict[uuid.UUID, RecurringTransaction], card_ids: set[uuid.UUID], today: date,
    unconverted: set[str],
) -> None:
    """What is still to be bought on the cards this month: the person's own
    part and, when the map has the people, theirs of what is already split."""
    tomorrow, end = today + timedelta(days=1), _month_end(today)
    cards = {
        account.id: _Card(account)
        for account in (await session.execute(select(Account).where(Account.id.in_(card_ids)))).scalars()
    }
    installments = [
        item for item in await projected_card_installments(session, workspace_id, cards, today)
        if tomorrow <= item.charged_on <= end
    ]
    registered: set[tuple[uuid.UUID, str]] = set()
    for rule in rules.values():
        if rule.account_id is None or rule.account_id not in cards:
            continue
        registered.add((rule.account_id, brand_key(rule.description or "")))
        amount = await _in(session, Decimal(str(rule.amount)), rule.currency, currency, today)
        if amount is None:
            unconverted.add(rule.currency)
            continue
        for day in get_occurrences_in_range(
            start=rule.next_occurrence, frequency=rule.frequency, end_date=rule.end_date, range_start=tomorrow,
            range_end=end + timedelta(days=1), intended_day=rule.day_of_month or rule.start_date.day,
            weekend_adjustment=rule.weekend_adjustment,
        ):
            filing.add(
                "dated", rule.category_id, amount if rule.type == "credit" else -amount,
                nature="debt" if rule.loan_account_id else "recurring", name=rule.description, on=day, on_card=True,
                into_asset=rule.asset_id is not None,
            )

    found = await detect_card_recurring(session, workspace_id, reference_date=today)
    subscriptions = [
        item for item in found.items if item.kind == CardRecurringKindEnum.SUBSCRIPTION and not item.hidden
    ]
    subscribed = {tx_id for item in subscriptions for tx_id in item.transaction_ids}
    coming = []
    for item in subscriptions:
        if not item.is_active or item.account_id not in cards or (item.account_id, item.brand) in registered:
            continue
        months_on = 1
        while (day := add_months(item.last_seen_date, months_on)) <= end:
            if day > today:
                coming.append((item, day))
            months_on += 1
    charged = {i.row.id for i in installments} | {tx_id for item, _ in coming for tx_id in item.transaction_ids}
    fractions = await own_share_service.fractions_for_ids(session, workspace_id, charged)
    others = (
        await own_share_service.others_shares(session, workspace_id, charged) if filing.person_of is not None else {}
    )
    payee_names = await _payee_names(session, workspace_id) if installments else {}
    for due in installments:
        value = await recurring_detector_service.amount_in_currency(session, due.row, currency)
        if value is None:
            unconverted.add(due.row.currency)
            continue
        name = f"{_clean_description(_shown_name(due.row, payee_names))} {due.number}/{due.total}"
        own = value * fractions.get(due.row.id, Decimal(1))
        if own:
            filing.add(
                "installment", due.row.category_id, -own, nature="installment", name=name, on=due.charged_on,
                on_card=True,
            )
        filing.add_others(
            "installment", due.row.category_id, own - value, others.get(due.row.id, []), name, due.charged_on
        )
    for item, day in coming:
        name = item.display_name or (item.merchant_names[-1] if item.merchant_names else item.brand)
        own = item.monthly_cost * own_share_service.weighted_fraction(
            item.transaction_ids, fractions, item.purchase_amounts
        )
        if own:
            filing.add(
                "subscription", item.category_id, -own, nature="subscription", name=name, on=day, on_card=True
            )
        # Each charge's others' part counts by its value, as its own part does.
        filing.add_others(
            "subscription", item.category_id, own - item.monthly_cost,
            _shares_by_value(item.transaction_ids, fractions, others, item.purchase_amounts), name, day,
        )

    for line in month.sheet:
        if line.kind == "budget" and line.card_undated > 0:
            category_id = uuid.UUID(line.key.split(":")[1])
            filing.add("budget", category_id, -line.card_undated, nature="budget", on_card=True)

    # The pace of the cards outside the budget, as the plan reads it for a
    # bill: no installment, no subscription, and nothing that did not repeat.
    days_left = (end - today).days
    if not days_left:
        return
    first = today - timedelta(days=TYPICAL_WINDOW_DAYS)
    planned = {line.category_id for line in month.budget_lines if line.direction == FlowDirectionEnum.OUTFLOW}
    zeroed = (await zeroed_by_month(session, workspace_id, [today.replace(day=1)]))[today.replace(day=1)]
    left_out = planned | zeroed | {line.category_id for line in plan.one_off_lines if line.category_id}
    items, _ = await _items(session, workspace_id, currency, first, today, unconverted)
    bought: list[tuple[Optional[uuid.UUID], Optional[uuid.UUID], Decimal]] = [
        (item.transaction_id, item.category_id, item.signed) for item in items
        if item.on_card and first <= item.on < today and item.installments is None
        and filing.group(item.category_id, item.signed, False) == "expenses"
    ]
    bought += [
        (tx.id, None, signed)
        for tx, signed, on_card, _ in await done_parts(
            session, workspace_id, currency, set(), card_ids, first, today - timedelta(days=1), unconverted,
            as_of=today, uncategorized=True,
        )
        if signed < 0 and not _is_installment(tx, on_card)
    ]
    natures = await _card_natures(session, workspace_id, first, today, today)
    pace: dict[tuple[Optional[uuid.UUID], MoneyMapNature], Decimal] = defaultdict(Decimal)
    for tx_id, category_id, signed in bought:
        if category_id in left_out or tx_id in subscribed or tx_id is None:
            continue
        nature: MoneyMapNature = "habit" if natures.get(tx_id) == "habit" else "one_off"
        pace[(category_id, nature)] -= signed
    for (category_id, nature), spent in pace.items():
        amount = (spent * days_left / TYPICAL_WINDOW_DAYS).quantize(CENT)
        if amount > 0:
            filing.add("typical", category_id, -amount, nature=nature, on_card=True)


async def _what_moved(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, parts: list[_Part],
    flags: dict[uuid.UUID, _Flags], liquid_ids: set[uuid.UUID], card_ids: set[uuid.UUID], today: date,
    steps: dict[MoneyMapBridgeKey, Decimal],
) -> None:
    """Row by row, what the accounts moved this month against what the map
    counts of it, by reason. The cash plan reads the same rows
    (``cash_plan_service._month_so_far``)."""
    counted: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    for part in parts:
        if part.transaction_id and part.account_id in liquid_ids:
            counted[part.transaction_id] += part.signed
    month_start = today.replace(day=1)
    inputs = await month_inputs(session, workspace_id, liquid_ids, card_ids, month_start, today)
    shares = await own_share_service.my_share_fractions(session, inputs.rows, workspace_id)
    for tx in inputs.rows:
        on_map = counted.pop(tx.id, ZERO)
        pair = inputs.other_side.get(tx.transfer_pair_id, set()) if tx.transfer_pair_id else set()
        value = ZERO
        if not pair or not pair <= liquid_ids:
            value = await recurring_detector_service.amount_in_currency(session, tx, currency) or ZERO
        apart = (value if tx.type == "credit" else -value) - on_map
        if not apart:
            continue
        flag = flags.get(tx.category_id) if tx.category_id else None
        reason: MoneyMapBridgeKey = "other"
        named_bill = _is_bill_payment(tx.payee or tx.description) or (flag is not None and _is_bill_payment(flag.name))
        if pair & card_ids or (tx.type == "debit" and named_bill):
            reason = "card_bills"
        elif not month_start <= _period(tx) <= _month_end(today):
            reason = "other_month"
        elif tx.id in shares:
            reason = "people"
        elif pair or (flag is not None and (flag.transfer or flag.ignored)):
            reason = "own_accounts"
        if reason != "other":  # what is left over is worked out at the end
            steps[reason] += apart
    # Counted this month by the map, moved in another.
    steps["other_month"] -= sum(counted.values(), ZERO)
