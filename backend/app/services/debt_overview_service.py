"""Everything owed, in one view (ADR 0126).

Nothing new is stored: the view reads what the other screens already know.
Loans come from their contract schedule (`account_service.get_loan_schedule`,
`loan_schedule`), card bills from the card's balance, installments from the
installment overview, income from Income × Consumption.

Two blocks, so a bill paid on time does not read as debt:

- with interest: loans with a rate (or without one entered yet), a card whose
  recent bill charged interest (revolving credit), a checking account below
  zero (overdraft);
- without interest: what the cards hold today to pay on their bills, the
  installments not yet charged to a card, and loans at a zero rate (an
  informal loan from a person, kept as a manual loan account).

A third block, contracts (ADR 0140): an asset still being paid off under a
contract, a property off-plan, a consortium quota or a fund's committed
capital, owes what its linked bills still pay plus the part of its contract
no bill schedules yet. It is debt, in the total owed and the monthly cost,
though no interest is charged.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.account import Account
from app.models.asset import Asset
from app.models.category import Category
from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.debt_overview import DebtCostPart, DebtItem, DebtOverviewResponse, DebtSummary
from app.services import account_service, asset_contribution_service, loan_schedule, own_share_service
from app.services._query_filters import signed_amount_expr, without_payload
from app.services.fx_rate_service import convert_or_none
from app.services.income_consumption_service import closed_months_income
from app.services.installment_overview_service import installment_overview
from app.services.own_share_service import Scope
from app.services.recurring_detector_service import amount_in_currency
from app.services.text_similarity import normalize_words

ZERO = Decimal("0")
ONE = Decimal("1")
CENT = Decimal("0.01")
YEAR_DAYS = 365
# A card is on revolving credit when one of its bills of about the last month
# and a half charged interest.
REVOLVING_LOOKBACK_DAYS = 45
# Recent card or overdraft charges projected over the next year.
PROJECTION_LOOKBACK_DAYS = 90
INCOME_MONTHS = 3
# A contract's share of the monthly cost: what its bills pay in the next 30 days.
MONTH_DAYS = 30

# Words of a charge that is the cost of a debt. On a card IOF alone is the tax
# on a purchase abroad, so it does not count; on a checking account it comes
# with the overdraft.
_CARD_INTEREST_WORDS = frozenset({"juros", "rotativo", "encargo", "encargos", "mora", "interest"})
_CHECKING_INTEREST_WORDS = _CARD_INTEREST_WORDS | {"iof", "overdraft"}

_KIND_ORDER = {"loan": 0, "revolving": 1, "overdraft": 2, "card_bill": 3, "installments": 4, "contract": 5}


def _dec(value) -> Decimal:
    return Decimal(str(value)) if value is not None else ZERO


def _cents(value: Optional[Decimal]) -> Optional[Decimal]:
    return value.quantize(CENT) if value is not None else None


class _Converter:
    """Amounts in the workspace currency, at today's stored rate."""

    def __init__(self, session: AsyncSession, currency: str, today: date):
        self.session = session
        self.currency = currency
        self.today = today
        self.unconverted: set[str] = set()

    async def __call__(self, amount: Optional[Decimal], from_currency: str) -> Optional[Decimal]:
        if amount is None:
            return None
        if from_currency.upper() == self.currency.upper():
            return amount
        converted, _ = await convert_or_none(
            self.session, amount, from_currency, self.currency, self.today, allow_fetch=False
        )
        if converted is None:
            self.unconverted.add(from_currency)
        return converted


def _is_interest(tx: Transaction, words: frozenset[str]) -> bool:
    return bool(words.intersection(normalize_words(tx.description) + normalize_words(tx.original_description)))


async def _charges(
    session: AsyncSession, workspace_id: uuid.UUID, account_ids: list[uuid.UUID], since: date, today: date
) -> list[Transaction]:
    """The debits of the last year on these accounts; filtered by words later."""
    if not account_ids:
        return []
    return list(
        (
            await session.execute(
                select(Transaction)
                .options(without_payload())
                .outerjoin(Category, Transaction.category_id == Category.id)
                .where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.account_id.in_(account_ids),
                    Transaction.type == "debit",
                    Transaction.is_ignored.is_(False),
                    or_(Transaction.category_id.is_(None), Category.is_ignored.is_(False)),
                    Transaction.date > since,
                    Transaction.date <= today,
                )
            )
        ).scalars()
    )


async def _open_since(session: AsyncSession, account_id: uuid.UUID, balance: Decimal, today: date) -> Optional[date]:
    """The day a balance below zero last crossed it, walking back from today."""
    account = await session.get(Account, account_id)
    if account is None:
        return None
    rows = (
        await session.execute(
            select(Transaction.date, signed_amount_expr(account.currency))
            .where(
                Transaction.account_id == account_id,
                Transaction.is_ignored.is_(False),
                Transaction.date <= today,
            )
            .order_by(Transaction.date.desc(), Transaction.created_at.desc())
        )
    ).all()
    running = balance
    for on, signed in rows:
        before = running - _dec(signed)
        if before >= 0:
            return on
        running = before
    return rows[-1][0] if rows else None


async def _allocated_interest(
    session: AsyncSession, workspace_id: uuid.UUID, since: date, today: date
) -> dict[uuid.UUID, Decimal]:
    """Interest of the split loan payments of the last year, per loan."""
    rows = (
        await session.execute(
            select(MortgagePaymentAllocation.loan_account_id, func.sum(MortgagePaymentAllocation.interest_amount))
            .join(Transaction, Transaction.id == MortgagePaymentAllocation.payment_transaction_id)
            .where(
                MortgagePaymentAllocation.workspace_id == workspace_id,
                Transaction.date > since,
                Transaction.date <= today,
            )
            .group_by(MortgagePaymentAllocation.loan_account_id)
        )
    ).all()
    return {loan_id: _dec(total) for loan_id, total in rows}


def _interest_to_pay(acc: dict, schedule: dict, debt: Decimal, method: str) -> tuple[Decimal, Decimal]:
    """The interest left on the loan, all of it and over the next 12 payments.

    Read from the loan screen's own projection, which counts the contract's
    readjustments, so the two never disagree. A payment that does not cover the
    interest has no projection to a payoff; what the contract charges until
    then is estimated from the balance.
    """
    projected = [_dec(row["interest"]) for row in schedule["projected_installments"]]
    if projected:
        return sum(projected, ZERO), sum(projected[:12], ZERO)
    rate_percent = _dec(acc["loan_interest_rate"])
    rows = loan_schedule.build_schedule(
        principal=_dec(acc["loan_original_amount"]),
        rate_percent=rate_percent,
        rate_period=acc["loan_rate_period"],
        term_months=acc["loan_term_months"],
        first_payment_date=acc["loan_first_payment_date"],
        method=method,
    )
    rate = loan_schedule.monthly_rate(rate_percent, acc["loan_rate_period"])
    return (
        loan_schedule.remaining_interest(rows, debt, method, rate),
        loan_schedule.remaining_interest(rows, debt, method, rate, months=12),
    )


async def _loan_item(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    acc: dict,
    debt: Decimal,
    allocated: dict[uuid.UUID, Decimal],
    since: date,
    today: date,
    to_ws: _Converter,
) -> Optional[DebtItem]:
    currency = acc["currency"]
    rate_entered = acc.get("loan_interest_rate")
    schedule = await account_service.get_loan_schedule(session, acc["id"], workspace_id)
    configured = bool(schedule and schedule.get("configured"))
    balance = await to_ws(debt, currency)
    if balance is None:
        return None
    item = DebtItem(
        kind="loan",
        name=acc.get("display_name") or acc["name"],
        account_id=acc["id"],
        loan_kind=acc.get("loan_kind"),
        currency=currency,
        balance=balance,
        interest_rate=_dec(rate_entered) if rate_entered is not None else None,
        rate_period=acc.get("loan_rate_period"),
    )
    interest_free = rate_entered is not None and _dec(rate_entered) == 0

    if not configured:
        item.missing_terms = [] if interest_free else list((schedule or {}).get("missing") or [])
        item.open_since = await _open_since(session, acc["id"], -debt, today)
        if interest_free:
            item.interest_remaining = ZERO
            item.interest_next_12m = ZERO
        return item

    method = acc["loan_amortization"]
    next_payment = schedule.get("next_payment")
    payment = _dec(next_payment["payment"]) if next_payment else _dec(schedule.get("monthly_payment"))
    item.monthly_payment = await to_ws(payment, currency)
    remaining, next_12m = _interest_to_pay(acc, schedule, debt, method)
    item.interest_remaining = await to_ws(remaining, currency)
    item.interest_next_12m = await to_ws(next_12m, currency)
    item.payoff_date = schedule.get("projected_payoff_date") or schedule.get("payoff_date")
    original = _dec(acc["loan_original_amount"])
    if original > 0:
        item.progress = max(ZERO, min(Decimal("1"), 1 - debt / original)).quantize(Decimal("0.0001"))

    if acc["id"] in allocated:
        paid = allocated[acc["id"]]
    else:
        paid = sum((_dec(row["interest"]) for row in schedule["installments"] if since < row["due_date"] <= today), ZERO)
        item.interest_paid_estimated = paid > 0
    item.interest_paid_12m = await to_ws(paid, currency) or ZERO
    return item


async def _contract_items(
    session: AsyncSession, workspace_id: uuid.UUID, today: date, to_ws: "_Converter"
) -> list[DebtItem]:
    """The assets still being paid off under a contract (ADR 0140): what their linked bills
    still pay plus the part of the contract no bill schedules yet."""
    assets = (
        await session.execute(
            select(Asset).where(
                Asset.workspace_id == workspace_id,
                Asset.is_archived.is_(False),
                or_(Asset.sell_date.is_(None), Asset.sell_date > today),
            )
        )
    ).scalars()
    items: list[DebtItem] = []
    for asset in assets:
        contract = await asset_contribution_service.contract_balance(session, asset, today)
        if contract is None:
            continue
        plan = contract.plan
        owed, unscheduled = contract.owed, contract.unscheduled
        open_ended, balance_unknown = contract.open_ended, contract.balance_unknown
        balance = await to_ws(owed, asset.currency)
        if balance is None:
            continue
        # The monthly installment, if a bill is monthly, the next payment, and
        # what falls in the next 30 days (a yearly call is not a month's cost).
        monthly_native = ZERO
        soon_native = ZERO
        for bill in (
            await session.execute(
                select(RecurringTransaction).where(
                    RecurringTransaction.workspace_id == workspace_id,
                    RecurringTransaction.asset_id == asset.id,
                )
            )
        ).scalars():
            if asset_contribution_service.bill_ended(bill):
                continue
            amount = abs(_dec(bill.amount)) * (1 if bill.type == "debit" else -1)
            if bill.frequency == "monthly":
                monthly_native += amount
            soon_native += amount * len(
                asset_contribution_service.bill_dates(bill, until=today + timedelta(days=MONTH_DAYS))
            )
        monthly = await to_ws(monthly_native, asset.currency) if monthly_native else None
        soon = await to_ws(soon_native, asset.currency) or ZERO
        next_payment = (
            await to_ws(_dec(plan["next_amount"]), asset.currency) if plan["next_amount"] is not None else None
        )
        items.append(
            DebtItem(
                kind="contract",
                name=asset.display_label,
                asset_id=asset.id,
                currency=asset.currency,
                balance=balance,
                monthly_payment=monthly,
                next_payment=next_payment,
                next_payment_date=plan["next_date"],
                due_next_30_days=soon,
                interest_rate=None,
                payoff_date=plan["last_date"],
                progress=contract.progress,
                unscheduled=(await to_ws(unscheduled, asset.currency)) if unscheduled > 0 else None,
                open_ended=open_ended,
                balance_unknown=balance_unknown,
            )
        )
    return items


async def build_debt_overview(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    reference_date: Optional[date] = None,
    scope: Scope = "all",
) -> DebtOverviewResponse:
    """Everything owed. ``scope`` says whose part (ADR 0180): the whole
    (default), the person's own, or what is someone else's. Only the
    installment purchases split with people have an owner; loans, cards,
    overdrafts and contracts are the person's own, so they stay in "all" and
    "mine" and are not someone else's. The monthly cost against income
    (`income_share`) always reads the person's own part."""
    today = reference_date or app_today()
    since = today - timedelta(days=YEAR_DAYS)
    workspace = await session.get(Workspace, workspace_id)
    currency = workspace.default_currency if workspace else get_settings().default_currency
    to_ws = _Converter(session, currency, today)

    accounts = await account_service.get_accounts(session, workspace_id)
    with_interest: list[DebtItem] = []
    without_interest: list[DebtItem] = []
    projected_from_charges = False

    # Loans: from their contract.
    allocated = await _allocated_interest(session, workspace_id, since, today)
    for acc in accounts:
        if acc["type"] != "loan":
            continue
        debt = max(ZERO, -_dec(acc["current_balance"]))
        if debt <= 0:
            continue
        item = await _loan_item(session, workspace_id, acc, debt, allocated, since, today, to_ws)
        if item is None:
            continue
        if item.interest_rate is not None and item.interest_rate == 0:
            without_interest.append(item)
        else:
            with_interest.append(item)

    # Cards and checking accounts: their interest charges.
    cards = [a for a in accounts if a["type"] == "credit_card"]
    checking = [a for a in accounts if a["type"] == "checking"]
    charges = await _charges(session, workspace_id, [a["id"] for a in cards + checking], since, today)
    by_account: dict[uuid.UUID, list[Transaction]] = {}
    for tx in charges:
        by_account.setdefault(tx.account_id, []).append(tx)

    async def interest_of(account_id: uuid.UUID, words: frozenset[str]) -> tuple[Decimal, Decimal, Optional[date]]:
        """Interest of the last year, of the projection window, and the last charge's day."""
        year = recent = ZERO
        last: Optional[date] = None
        for tx in by_account.get(account_id, []):
            if not _is_interest(tx, words):
                continue
            value = await amount_in_currency(session, tx, currency)
            if value is None:
                to_ws.unconverted.add(tx.currency)
                continue
            year += value
            if tx.date > today - timedelta(days=PROJECTION_LOOKBACK_DAYS):
                recent += value
            last = max(last, tx.date) if last else tx.date
        return year, recent, last

    # The installments not yet charged, per account. A connected card's balance
    # is the bank's, which already holds them (the limit they use), so they
    # come off its line and are listed once, as installments.
    overview = await installment_overview(session, workspace_id, today)
    to_ws.unconverted.update(overview.unconverted_currencies)
    uncharged: dict[uuid.UUID, Decimal] = {}
    for purchase in overview.purchases:
        if purchase.uncharged_amount:
            uncharged[purchase.account_id] = uncharged.get(purchase.account_id, ZERO) + purchase.uncharged_amount
    line_accounts: dict[str, list[uuid.UUID]] = {}
    for acc in cards:
        if acc.get("shared_balance_group"):
            line_accounts.setdefault(acc["shared_balance_group"], []).append(acc["id"])

    seen_lines: set[str] = set()
    for acc in cards:
        # Cards on one shared credit line repeat one balance: count it once.
        line = acc.get("shared_balance_group")
        if line:
            if line in seen_lines:
                continue
            seen_lines.add(line)
        owed = max(ZERO, -_dec(acc["current_balance"]))
        year, recent, last = await interest_of(acc["id"], _CARD_INTEREST_WORDS)
        if owed <= 0:
            continue
        balance = await to_ws(owed, acc["currency"])
        if balance is None:
            continue
        if acc.get("connection_id"):
            on_line = line_accounts[line] if line else [acc["id"]]
            ahead = sum((uncharged.get(i, ZERO) for i in on_line), ZERO)
            balance = max(ZERO, balance - ahead)
            if balance <= 0:
                continue
        revolving = last is not None and last > today - timedelta(days=REVOLVING_LOOKBACK_DAYS)
        item = DebtItem(
            kind="revolving" if revolving else "card_bill",
            name=acc.get("display_name") or acc["name"],
            account_id=acc["id"],
            currency=acc["currency"],
            balance=balance,
            interest_paid_12m=year,
            interest_paid_estimated=year > 0,
        )
        if revolving:
            item.interest_next_12m = recent / 3 * 12
            projected_from_charges = projected_from_charges or recent > 0
            with_interest.append(item)
        else:
            item.payoff_date = acc.get("next_due_date")
            without_interest.append(item)

    for acc in checking:
        balance_now = _dec(acc["current_balance"])
        if balance_now >= 0:
            continue
        balance = await to_ws(-balance_now, acc["currency"])
        if balance is None:
            continue
        year, recent, _ = await interest_of(acc["id"], _CHECKING_INTEREST_WORDS)
        projected_from_charges = projected_from_charges or recent > 0
        with_interest.append(
            DebtItem(
                kind="overdraft",
                name=acc.get("display_name") or acc["name"],
                account_id=acc["id"],
                currency=acc["currency"],
                balance=balance,
                interest_paid_12m=year,
                interest_paid_estimated=year > 0,
                interest_next_12m=recent / 3 * 12,
                open_since=await _open_since(session, acc["id"], balance_now, today),
            )
        )

    # Installments not yet charged to a card, each with the person's own
    # fraction (a purchase split with people), read only for the split rows.
    sources = [p.source_id for p in overview.purchases if p.source_id]
    fractions = await own_share_service.fractions_for_ids(session, workspace_id, sources)
    people = await own_share_service.others_by_transaction(session, workspace_id, fractions)
    own: dict[str, Decimal] = {
        p.key: fractions.get(p.source_id, ONE) if p.source_id else ONE for p in overview.purchases
    }
    for purchase in overview.purchases:
        if not purchase.uncharged_amount or purchase.uncharged_amount <= 0:
            continue
        fraction = own[purchase.key]
        k = own_share_service.scoped(ONE, fraction, scope)
        if k == 0:
            continue
        split = fraction != ONE
        without_interest.append(
            DebtItem(
                kind="installments",
                name=purchase.display_name or purchase.description,
                account_id=purchase.account_id,
                currency=purchase.currency,
                balance=purchase.uncharged_amount * k,
                monthly_payment=purchase.monthly_amount * k if purchase.monthly_amount is not None else None,
                payoff_date=purchase.ends_on,
                remaining_installments=purchase.uncharged_count,
                total_installments=purchase.total_installments,
                interest_rate=ZERO,
                mine_balance=(purchase.uncharged_amount * fraction).quantize(CENT) if split else None,
                others_balance=(purchase.uncharged_amount * (ONE - fraction)).quantize(CENT) if split else None,
                others=people.get(purchase.source_id, []) if split and purchase.source_id else [],
            )
        )
    due_next = [(p, p.due_next_month or ZERO) for p in overview.purchases]
    if scope == "all":
        next_month_installments = overview.committed_by_month[0].amount if overview.committed_by_month else ZERO
    else:
        next_month_installments = sum(
            (v * own_share_service.scoped(ONE, own[p.key], scope) for p, v in due_next), ZERO
        )
    # What the person's own part costs a month, for the share of income.
    mine_installments = sum((v * own[p.key] for p, v in due_next), ZERO)
    if scope == "others":
        # Loans, cards, overdrafts and contracts are the person's own.
        with_interest = []
        without_interest = [i for i in without_interest if i.kind == "installments"]

    contracts = [] if scope == "others" else await _contract_items(session, workspace_id, today, to_ws)

    for item in with_interest + without_interest + contracts:
        for field in (
            "balance", "monthly_payment", "interest_paid_12m", "interest_remaining", "interest_next_12m",
            "next_payment", "due_next_30_days",
        ):
            setattr(item, field, _cents(getattr(item, field)))
    with_interest.sort(key=lambda i: (-i.balance, i.name))
    without_interest.sort(key=lambda i: (_KIND_ORDER[i.kind], -i.balance, i.name))
    contracts.sort(key=lambda i: (-i.balance, i.name))

    total_contracts = sum((i.balance for i in contracts), ZERO)
    total_debt = sum((i.balance for i in with_interest), ZERO) + total_contracts
    total_commitments = sum((i.balance for i in without_interest), ZERO)
    loan_payments = sum(
        (i.monthly_payment or ZERO for i in with_interest + without_interest if i.kind == "loan"), ZERO
    )
    contract_payments = sum((i.due_next_30_days or ZERO for i in contracts), ZERO)
    monthly_cost = (loan_payments + contract_payments + next_month_installments).quantize(CENT)
    cost_parts: list[DebtCostPart] = []
    for item in with_interest + without_interest:
        if item.kind == "loan" and item.monthly_payment:
            cost_parts.append(
                DebtCostPart(group="loans", name=item.name, account_id=item.account_id, amount=item.monthly_payment)
            )
    for item in contracts:
        if item.due_next_30_days:
            cost_parts.append(
                DebtCostPart(group="contracts", name=item.name, account_id=item.account_id, amount=item.due_next_30_days)
            )
    for purchase in overview.purchases:
        k = own_share_service.scoped(ONE, own[purchase.key], scope)
        if purchase.due_next_month and k != 0:
            cost_parts.append(
                DebtCostPart(
                    group="installments",
                    name=purchase.display_name or purchase.description,
                    account_id=purchase.account_id,
                    amount=(purchase.due_next_month * k).quantize(CENT),
                )
            )
    order = {"loans": 0, "contracts": 1, "installments": 2}
    cost_parts.sort(key=lambda p: (order[p.group], -p.amount, p.name))

    closed, income_unconverted = await closed_months_income(
        session, workspace_id, reference_date=today, months=INCOME_MONTHS
    )
    to_ws.unconverted.update(income_unconverted)
    average_income = (sum(closed, ZERO) / len(closed)).quantize(CENT) if closed else None
    # Always the person's own part of the cost, whatever the scope.
    own_cost = (loan_payments + contract_payments + mine_installments).quantize(CENT) if scope != "others" else (
        mine_installments.quantize(CENT)
    )
    income_share = (
        (own_cost / average_income).quantize(Decimal("0.0001"))
        if average_income and average_income > 0
        else None
    )

    everything = with_interest + without_interest + contracts
    ends = [i.payoff_date for i in everything if i.payoff_date]
    return DebtOverviewResponse(
        workspace_id=workspace_id,
        scope=scope,
        currency=currency,
        today=today,
        summary=DebtSummary(
            total_debt=total_debt,
            total_contracts=total_contracts,
            total_commitments=total_commitments,
            grand_total=total_debt + total_commitments,
            monthly_cost=monthly_cost,
            average_income=average_income,
            income_months=len(closed),
            income_share=income_share,
            interest_paid_12m=sum((i.interest_paid_12m for i in everything), ZERO),
            interest_next_12m=sum((i.interest_next_12m or ZERO for i in everything), ZERO),
            interest_next_12m_estimated=projected_from_charges,
            debt_free_on=max(ends) if ends else None,
            debt_free_on_partial=any(i.payoff_date is None for i in everything),
        ),
        monthly_cost_parts=cost_parts,
        with_interest=with_interest,
        without_interest=without_interest,
        contracts=contracts,
        unconverted_currencies=sorted(to_ws.unconverted),
    )
