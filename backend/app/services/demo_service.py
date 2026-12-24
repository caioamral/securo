"""The public demo (ADR 0101): a throwaway account per visitor, with fictional data.

`start` opens one: an account nobody can sign in to (its password is a secret
thrown away at once), its personal workspace marked `is_demo`, and the same
fictional finances every visitor gets, dated from today so the reports always
have a recent past and a near future. The visitor holds the session token in
their browser; what they change is theirs alone, and a new visitor starts
from the same data.

Every demo is deleted after DEMO_SESSION_HOURS, by `purge_expired`, which a
new demo runs first and the worker runs on a schedule. The number alive at
once is capped (DEMO_MAX_SESSIONS) so visitors cannot grow the database.

The rows are written directly rather than through `transaction_service`: the
data is known to be consistent, and the services' per-row rules, matching and
commits would make a visitor wait seconds for the first page.
"""
from __future__ import annotations

import random
import secrets
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

from fastapi_users.password import PasswordHelper
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.account import Account
from app.models.account_reserved_balance import AccountReservedBalance
from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.models.budget import Budget
from app.models.category import Category
from app.models.goal import Goal
from app.models.group import Group, GroupMember
from app.models.group_settlement import GroupSettlement
from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.models.payee import Payee
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
from app.models.user import User
from app.models.workspace import Workspace
from app.services import asset_income_service, loan_schedule, mortgage_service, onboarding_service, user_removal_service
from app.services.category_defaults import default_category_key_for_name
from app.services.category_service import create_default_categories
from app.services.credit_card_service import apply_effective_date
from app.services.rule_people_service import PEOPLE_GROUP_NOTE
from app.services.rule_service import create_default_rules
from app.services.workspace_service import create_personal_workspace_for_user

#: The address a demo account carries: a reserved documentation domain, so it
#: never names a mailbox.
DEMO_EMAIL_DOMAIN = "demo.example.com"

#: How many expired demos one new demo deletes before it starts.
PURGE_ON_START = 10

_CENTS = Decimal("0.01")


class DemoUnavailable(Exception):
    """The demo cannot start now; `code` says why."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class DemoSession:
    user: User
    workspace: Workspace
    expires_at: datetime


# ---------------------------------------------------------------------------
# Texts, by language
# ---------------------------------------------------------------------------

_TEXTS: dict[str, dict[str, Any]] = {
    "pt": {
        "workspace": "Demonstração",
        "display_name": "Visitante",
        "checking": "Conta Corrente",
        "savings": "Poupança",
        "card": "Cartão de Crédito",
        "opening": "Saldo inicial",
        "salary": "Salário",
        "employer": "Empresa Exemplo Ltda",
        "freelance": "Projeto freelance",
        "client": "Cliente Fictício",
        "rent": "Aluguel",
        "landlord": "Imobiliária Lar Doce",
        "energy": "Conta de luz",
        "power": "Energia Clara",
        "internet": "Internet fibra",
        "isp": "NetVelox",
        "gym": "Academia Movimento",
        "streaming": "StreamFlix",
        "music": "Música+",
        "course": "Curso Online Aprender",
        "groceries": ["Supermercado Bom Preço", "Hortifruti Verde", "Mercadinho da Esquina"],
        "food": ["Restaurante Sabor Caseiro", "Padaria Pão Quente", "Pizzaria Napoli", "Delivery Rápido"],
        "fuel": "Posto Estrela",
        "ride": "Corrida Já",
        "pharmacy": "Farmácia Saúde",
        "leisure": ["Cinema Central", "Teatro da Praça", "Parque Aventura"],
        "shopping": ["Loja Central", "Magazine Exemplo"],
        "care": "Salão Beleza Pura",
        "tv": "Smart TV 50\"",
        "electronics": "Eletro Exemplo",
        "to_savings": "Transferência para a poupança",
        "card_payment": "Pagamento da fatura",
        "goal_emergency": "Reserva de emergência",
        "goal_trip": "Viagem de férias",
        "asset": "Tesouro Selic (exemplo)",
        "reserve": "Caixinha da viagem (exemplo)",
        "car_asset": "Carro (exemplo)",
        "consortium": "Consórcio de imóvel (exemplo)",
        "consortium_payment": "Parcela do consórcio",
        "fund": "Fundo imobiliário EXPL11 (exemplo)",
        "fund_payout": "RENDIMENTO - FII EXEMPLO - EXPL11",
        "fund_category": "Rendimentos de investimentos",
        "car_loan": "Financiamento do carro",
        "car_loan_opening": "Contrato do financiamento",
        "car_loan_payment": "Prestação do financiamento do carro",
        "family_loan": "Empréstimo da família",
        "family_loan_opening": "Empréstimo recebido",
        "people": "Pessoas",
        "me": "Eu",
        "partner": "Marina",
        "friend": "Rafael",
        "shared_dinner": "Jantar a dois (dividido)",
        "concert": "Ingressos do show (Rafael)",
        "paid_back": "Pix recebido Marina",
        "unsorted": ["PIX Marcos Silva", "Compra Loja 4471", "Mercado Pago*Vendedor", "Tarifa avulsa", "Pagto Boleto 8830"],
    },
    "en": {
        "workspace": "Demo",
        "display_name": "Visitor",
        "checking": "Checking Account",
        "savings": "Savings",
        "card": "Credit Card",
        "opening": "Opening balance",
        "salary": "Salary",
        "employer": "Example Corp",
        "freelance": "Freelance project",
        "client": "Fictional Client",
        "rent": "Rent",
        "landlord": "Sweet Home Realty",
        "energy": "Electricity bill",
        "power": "Bright Power Co.",
        "internet": "Fiber internet",
        "isp": "NetVelox",
        "gym": "Movement Gym",
        "streaming": "StreamFlix",
        "music": "Music+",
        "course": "Learn Online Course",
        "groceries": ["Good Price Market", "Green Grocer", "Corner Store"],
        "food": ["Home Taste Diner", "Warm Bread Bakery", "Napoli Pizza", "Quick Delivery"],
        "fuel": "Star Gas Station",
        "ride": "RideNow",
        "pharmacy": "Health Pharmacy",
        "leisure": ["Central Cinema", "Square Theater", "Adventure Park"],
        "shopping": ["Central Store", "Example Mart"],
        "care": "Pure Beauty Salon",
        "tv": "50\" Smart TV",
        "electronics": "Example Electronics",
        "to_savings": "Transfer to savings",
        "card_payment": "Credit card payment",
        "goal_emergency": "Emergency fund",
        "goal_trip": "Vacation trip",
        "asset": "Treasury bond (example)",
        "reserve": "Travel pocket (example)",
        "car_asset": "Car (example)",
        "consortium": "Property consortium (example)",
        "consortium_payment": "Consortium installment",
        "fund": "Real estate fund EXPL11 (example)",
        "fund_payout": "DIVIDEND - EXAMPLE FUND - EXPL11",
        "fund_category": "Investment income",
        "car_loan": "Car loan",
        "car_loan_opening": "Loan contract",
        "car_loan_payment": "Car loan installment",
        "family_loan": "Loan from family",
        "family_loan_opening": "Loan received",
        "people": "People",
        "me": "Me",
        "partner": "Marina",
        "friend": "Rafael",
        "shared_dinner": "Dinner for two (split)",
        "concert": "Concert tickets (Rafael)",
        "paid_back": "Transfer received Marina",
        "unsorted": ["Transfer Marcos Silva", "Store purchase 4471", "Marketplace*Seller", "Misc. fee", "Bill payment 8830"],
    },
}


def _language(requested: Optional[str]) -> tuple[str, str, str, Decimal]:
    """(text key, stored language, currency, scale) for the language asked for.

    The demo is Brazilian by default (reais, Portuguese): no language asked for
    gets that. Only a visitor who explicitly asks for another language gets
    English and dollars, with the amounts scaled to what the same life costs there.
    """
    if not requested or requested.lower().startswith("pt"):
        return "pt", "pt-PT" if (requested or "").lower() == "pt-pt" else "pt-BR", "BRL", Decimal("1")
    return "en", "en", "USD", Decimal("0.4")


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def active_count(session: AsyncSession) -> int:
    return (
        await session.scalar(
            select(func.count(User.id)).where(User.demo_expires_at.is_not(None), User.demo_expires_at > _now())
        )
    ) or 0


async def purge_expired(
    session: AsyncSession,
    limit: Optional[int] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> int:
    """Delete demos past their time, oldest first; returns how many.

    ``workspace_id`` limits it to the demo whose workspace that is, for a job
    that runs one workspace at a time with row security on.
    """
    query = (
        select(User)
        .where(User.demo_expires_at.is_not(None), User.demo_expires_at <= _now())
        .order_by(User.demo_expires_at)
    )
    if workspace_id is not None:
        query = query.where(
            User.id.in_(
                select(Workspace.created_by_user_id).where(Workspace.id == workspace_id)
            )
        )
    if limit is not None:
        query = query.limit(limit)
    expired = (await session.scalars(query)).all()
    for user in expired:
        await user_removal_service.remove_user(session, user)
    return len(expired)


async def start(session: AsyncSession, language: Optional[str] = None) -> DemoSession:
    """Open a demo for a new visitor, seeded and committed."""
    settings = get_settings()
    # Not before the instance has its administrator: the first-run setup is
    # the first thing a new instance does, and a demo is not it.
    has_owner = await session.scalar(
        select(func.count(User.id)).where(User.demo_expires_at.is_(None))
    )
    if not has_owner:
        raise DemoUnavailable("not_set_up", "This instance isn't set up yet.")
    await purge_expired(session, PURGE_ON_START)
    if await active_count(session) >= settings.demo_max_sessions:
        raise DemoUnavailable("full", "The demo is full right now. Try again later.")

    key, stored_language, currency, scale = _language(language)
    texts = _TEXTS[key]
    expires_at = _now() + timedelta(hours=settings.demo_session_hours)
    user = User(
        email=f"visitor-{secrets.token_hex(8)}@{DEMO_EMAIL_DOMAIN}",
        hashed_password=PasswordHelper().hash(secrets.token_urlsafe(32)),
        is_active=True,
        is_superuser=False,
        is_verified=True,
        password_set_at=None,
        demo_expires_at=expires_at,
        preferences={
            "language": stored_language,
            "currency_display": currency,
            "date_format": "DD/MM/YYYY" if key == "pt" else "MM/DD/YYYY",
            "display_name": texts["display_name"],
            "onboarding_completed": True,
        },
    )
    session.add(user)
    await session.flush()
    workspace = await create_personal_workspace_for_user(session, user)
    workspace.name = texts["workspace"]
    workspace.is_demo = True
    workspace.icon = "sparkles"
    workspace.color = "#f59e0b"
    workspace.onboarding = onboarding_service.skipped_record()
    await create_default_categories(session, user.id, stored_language, workspace_id=workspace.id, commit=False)
    await create_default_rules(session, user.id, stored_language, workspace_id=workspace.id, commit=False)
    await _seed(session, user, workspace, texts, currency, scale)
    await session.commit()
    await session.refresh(user)
    await session.refresh(workspace)
    return DemoSession(user=user, workspace=workspace, expires_at=expires_at)


# ---------------------------------------------------------------------------
# The fictional finances
# ---------------------------------------------------------------------------


def _month_start(day: date, back: int = 0) -> date:
    year, month = day.year, day.month - back
    year += (month - 1) // 12
    month = (month - 1) % 12 + 1
    return date(year, month, 1)


def _add_months(day: date, months: int) -> date:
    first = _month_start(day, -months)
    return _on_day(first, day.day)


def _on_day(month: date, day: int) -> date:
    following = _month_start(month, -1)
    last = (following - timedelta(days=1)).day
    return month.replace(day=min(day, last))


def _next_on_day(today: date, day: int) -> date:
    this_month = _on_day(_month_start(today), day)
    return this_month if this_month > today else _on_day(_month_start(today, -1), day)


class _Seeder:
    """Writes one demo's rows; every amount and date comes from a fixed seed."""

    #: Months of history before the current one.
    MONTHS = 6

    def __init__(
        self,
        session: AsyncSession,
        user: User,
        workspace: Workspace,
        texts: dict,
        currency: str,
        scale: Decimal,
    ) -> None:
        self.session = session
        self.user = user
        self.workspace = workspace
        self.texts = texts
        self.currency = currency
        self.scale = scale
        self.today = app_today()
        self.start = _month_start(self.today, self.MONTHS)
        self.rng = random.Random(2026)
        self.categories: dict[str, uuid.UUID] = {}
        self.payees: dict[str, uuid.UUID] = {}
        self.rows: list[Transaction] = []

    # -- helpers -----------------------------------------------------------

    def money(self, value: float | Decimal) -> Decimal:
        return (Decimal(str(value)) * self.scale).quantize(_CENTS, rounding=ROUND_HALF_UP)

    def between(self, low: float, high: float) -> Decimal:
        return self.money(round(self.rng.uniform(low, high), 2))

    def payee(self, name: str) -> uuid.UUID:
        found = self.payees.get(name)
        if found is None:
            payee = Payee(id=uuid.uuid4(), user_id=self.user.id, workspace_id=self.workspace.id, name=name)
            self.session.add(payee)
            found = self.payees[name] = payee.id
        return found

    def add(
        self,
        account: Account,
        when: date,
        description: str,
        amount: Decimal,
        kind: str,
        category: Optional[str],
        *,
        payee: Optional[str] = None,
        source: str = "manual",
        **extra,
    ) -> Transaction:
        tx = Transaction(
            id=uuid.uuid4(),
            user_id=self.user.id,
            workspace_id=self.workspace.id,
            account_id=account.id,
            category_id=self.categories.get(category) if category else None,
            category_source="manual" if category else None,
            payee_id=self.payee(payee) if payee else None,
            description=description,
            amount=amount,
            currency=self.currency,
            date=when,
            type=kind,
            source=source,
            status="posted" if when <= self.today else "pending",
            amount_primary=amount,
            fx_rate_used=Decimal("1"),
            is_read=True,
            **extra,
        )
        apply_effective_date(tx, account)
        self.rows.append(tx)
        return tx

    def transfer(self, source: Account, target: Account, when: date, description: str, amount: Decimal) -> None:
        pair = uuid.uuid4()
        self.add(source, when, description, amount, "debit", "transfers", source="transfer", transfer_pair_id=pair)
        self.add(target, when, description, amount, "credit", "transfers", source="transfer", transfer_pair_id=pair)

    def months(self) -> list[date]:
        return [_month_start(self.today, back) for back in range(self.MONTHS, -1, -1)]

    def past(self, when: date) -> bool:
        return self.start <= when <= self.today

    # -- the data ----------------------------------------------------------

    async def run(self) -> None:
        categories = (
            await self.session.scalars(select(Category).where(Category.workspace_id == self.workspace.id))
        ).all()
        for category in categories:
            key = default_category_key_for_name(category.name)
            if key:
                self.categories.setdefault(key, category.id)
        # The income group, where the fund's payouts get a category of their own.
        self.income_group = next(
            (c.group_id for c in categories if default_category_key_for_name(c.name) == "salary"), None
        )

        t = self.texts
        checking = self.account(t["checking"], "checking", 4200)
        savings = self.account(t["savings"], "savings", 12000)
        card = self.account(
            t["card"], "credit_card", 0, credit_limit=8000, statement_close_day=3, payment_due_day=10
        )
        await self.session.flush()
        for account, amount in ((checking, 4200), (savings, 12000)):
            self.add(account, self.start, t["opening"], self.money(amount), "credit", None, source="opening_balance")

        recurring = {
            "salary": self.recurring(checking, t["salary"], 7800, "credit", "salary", 5),
            "rent": self.recurring(checking, t["rent"], 2100, "debit", "housing", 10),
            "internet": self.recurring(checking, t["internet"], 119.90, "debit", "housing", 20),
            "gym": self.recurring(checking, t["gym"], 99.90, "debit", "health", 7),
            "streaming": self.recurring(card, t["streaming"], 39.90, "debit", "subscriptions", 12),
            "music": self.recurring(card, t["music"], 21.90, "debit", "subscriptions", 18),
            "course": self.recurring(card, t["course"], 149.00, "debit", "education", 22),
        }
        payees = {
            "salary": t["employer"], "rent": t["landlord"], "internet": t["isp"], "gym": t["gym"],
            "streaming": t["streaming"], "music": t["music"], "course": t["course"],
        }

        for index, month in enumerate(self.months()):
            for name, record in recurring.items():
                when = _on_day(month, record.day_of_month or 1)
                if self.past(when):
                    self.add(
                        checking if record.account_id == checking.id else card,
                        when, record.description, record.amount, record.type,
                        _key_of(self.categories, record.category_id),
                        payee=payees[name], recurring_transaction_id=record.id,
                    )
            self.monthly_spending(month, index, checking, card, savings)

        self.installments(card)
        shared = self.shared(checking, card)
        self.card_payments(checking, card)
        self.unsorted(checking, card)
        self.fund(checking)
        self.session.add_all(self.rows)
        self.budgets()
        self.goals()
        self.asset()
        self.reserve(checking)
        self.consortium(checking)
        await self.debts(checking)
        await self.people(*shared)
        # The fund's payouts reach it as a sync would link them (ADR 0139).
        await self.session.flush()
        await asset_income_service.match(self.session, self.workspace.id)

    def account(self, name: str, kind: str, balance: float, **card) -> Account:
        account = Account(
            id=uuid.uuid4(),
            user_id=self.user.id,
            workspace_id=self.workspace.id,
            name=name,
            type=kind,
            balance=self.money(balance),
            currency=self.currency,
            **{key: (self.money(value) if key == "credit_limit" else value) for key, value in card.items()},
        )
        self.session.add(account)
        return account

    def recurring(
        self, account: Account, description: str, amount: float, kind: str, category: str, day: int
    ) -> RecurringTransaction:
        value = self.money(amount)
        record = RecurringTransaction(
            id=uuid.uuid4(),
            user_id=self.user.id,
            workspace_id=self.workspace.id,
            account_id=account.id,
            category_id=self.categories.get(category),
            description=description,
            amount=value,
            currency=self.currency,
            type=kind,
            frequency="monthly",
            day_of_month=day,
            start_date=_on_day(self.start, day),
            next_occurrence=_next_on_day(self.today, day),
            is_active=True,
            auto_generate=False,
            amount_primary=value,
            fx_rate_used=Decimal("1"),
        )
        self.session.add(record)
        return record

    def monthly_spending(self, month: date, index: int, checking: Account, card: Account, savings: Account) -> None:
        t = self.texts
        rng = self.rng

        def on(day: int) -> date:
            return _on_day(month, day)

        if index in (2, 4):
            when = on(15)
            if self.past(when):
                self.add(checking, when, t["freelance"], self.money(1200), "credit", "salary", payee=t["client"])
        when = on(15)
        if self.past(when):
            self.add(checking, when, t["energy"], self.between(180, 260), "debit", "housing", payee=t["power"])
        when = on(6)
        if self.past(when):
            self.transfer(checking, savings, when, t["to_savings"], self.money(800))

        for week in range(4):
            when = on(2 + week * 7 + rng.randint(0, 3))
            if self.past(when):
                store = rng.choice(t["groceries"])
                self.add(card, when, store, self.between(160, 420), "debit", "groceries", payee=store)
        for _ in range(rng.randint(4, 7)):
            when = on(rng.randint(1, 28))
            if self.past(when):
                place = rng.choice(t["food"])
                self.add(card, when, place, self.between(28, 150), "debit", "food", payee=place)
        for _ in range(2):
            when = on(rng.randint(1, 28))
            if self.past(when):
                self.add(card, when, t["fuel"], self.between(180, 250), "debit", "transport", payee=t["fuel"])
        for _ in range(rng.randint(3, 7)):
            when = on(rng.randint(1, 28))
            if self.past(when):
                self.add(card, when, t["ride"], self.between(14, 45), "debit", "transport", payee=t["ride"])
        for _ in range(rng.randint(1, 2)):
            when = on(rng.randint(1, 28))
            if self.past(when):
                self.add(card, when, t["pharmacy"], self.between(30, 120), "debit", "health", payee=t["pharmacy"])
        for _ in range(rng.randint(1, 2)):
            when = on(rng.randint(1, 28))
            if self.past(when):
                place = rng.choice(t["leisure"])
                self.add(card, when, place, self.between(40, 160), "debit", "leisure", payee=place)
        if rng.random() < 0.8:
            when = on(rng.randint(1, 28))
            if self.past(when):
                store = rng.choice(t["shopping"])
                self.add(card, when, store, self.between(80, 380), "debit", "shopping", payee=store)
        when = on(rng.randint(8, 25))
        if self.past(when):
            self.add(card, when, t["care"], self.between(50, 90), "debit", "personal_care", payee=t["care"])

    def unsorted(self, checking: Account, card: Account) -> None:
        """A few recent rows no rule recognized: what the demo's tour leaves for the person to sort."""
        for index, description in enumerate(self.texts["unsorted"]):
            when = self.today - timedelta(days=3 + index * 4)
            self.add(
                checking if index % 2 == 0 else card,
                when, description, self.money(35 + index * 27.5), "debit", None,
            )

    def installments(self, card: Account) -> None:
        """A television bought three months ago in ten installments."""
        t = self.texts
        bought = _on_day(_month_start(self.today, 3), 14)
        parcel = self.money(279.90)
        series = uuid.uuid4()
        for number in range(1, 11):
            self.add(
                card, _add_months(bought, number - 1), t["tv"], parcel, "debit", "shopping",
                payee=t["electronics"],
                installment_number=number,
                total_installments=10,
                # Shopping is reducible; this one purchase could have been
                # skipped: a type of its own (ADR 0124).
                spending_type_override="cuttable",
                installment_total_amount=parcel * 10,
                installment_purchase_date=bought,
                installment_series_id=series,
            )

    def shared(self, checking: Account, card: Account) -> tuple[list[Transaction], Transaction, list[Transaction]]:
        """A dinner a month split with one person, who pays her half back the
        month after, and tickets bought whole for another."""
        t = self.texts
        dinners: list[Transaction] = []
        paid_back: list[Transaction] = []
        for n, month in enumerate(self.months()):
            # She pays back half of the dinner of the month before.
            if dinners and self.past(when := _on_day(month, 6)):
                paid_back.append(self.add(checking, when, t["paid_back"], dinners[-1].amount / 2, "credit", "food"))
            # Another day and another price each month, or it would read as a subscription.
            if self.past(when := _on_day(month, (3, 9, 5)[n % 3])):
                dinners.append(self.add(card, when, t["shared_dinner"], self.money((160, 124, 188, 142)[n % 4]), "debit", "food"))
        tickets = self.add(
            card, max(_month_start(self.today), self.today - timedelta(days=2)), t["concert"], self.money(240), "debit",
            "leisure",
        )
        return dinners, tickets, paid_back

    async def people(self, dinners: list[Transaction], tickets: Transaction, paid_back: list[Transaction]) -> None:
        """Who the shared rows are shared with (ADR 0230)."""
        t, workspace_id = self.texts, self.workspace.id
        group = Group(
            id=uuid.uuid4(), user_id=self.user.id, workspace_id=workspace_id, name=t["people"],
            default_currency=self.currency, notes=PEOPLE_GROUP_NOTE,
        )
        self.session.add(group)
        await self.session.flush()
        me, partner, friend = (
            GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=workspace_id, name=name, is_self=name == t["me"])
            for name in (t["me"], t["partner"], t["friend"])
        )
        self.session.add_all([me, partner, friend])
        await self.session.flush()
        for tx, shares in [*((dinner, (me, partner)) for dinner in dinners), (tickets, (friend,))]:
            self.session.add_all(
                TransactionSplit(
                    transaction_id=tx.id, workspace_id=workspace_id, group_member_id=member.id,
                    share_amount=tx.amount / len(shares), share_type="equal",
                )
                for member in shares
            )
        self.session.add_all(
            GroupSettlement(
                group_id=group.id, workspace_id=workspace_id, from_member_id=partner.id, to_member_id=me.id,
                amount=tx.amount, currency=self.currency, date=tx.date, receiver_transaction_id=tx.id,
            )
            for tx in paid_back
        )

    def card_payments(self, checking: Account, card: Account) -> None:
        """Each bill that came due paid in full from the checking account."""
        due: dict[date, Decimal] = {}
        for tx in self.rows:
            if tx.account_id == card.id and tx.type == "debit" and tx.status == "posted":
                due[tx.effective_date] = due.get(tx.effective_date, Decimal("0")) + tx.amount
        for when, total in sorted(due.items()):
            if when <= self.today:
                self.transfer(checking, card, when, self.texts["card_payment"], total)

    def budgets(self) -> None:
        month = _month_start(self.today)
        for key, amount, on_card in (
            ("groceries", 1400, 1400),
            ("food", 700, 700),
            ("transport", 650, 650),
            ("leisure", 300, 300),
            ("shopping", 450, 450),
            ("health", 300, 150),
            ("housing", 2500, 0),
        ):
            category = self.categories.get(key)
            if category is None:
                continue
            value = self.money(amount)
            self.session.add(
                Budget(
                    user_id=self.user.id,
                    workspace_id=self.workspace.id,
                    category_id=category,
                    amount=value,
                    card_amount=self.money(on_card),
                    month=month,
                    is_recurring=True,
                    currency=self.currency,
                    amount_primary=value,
                )
            )

    def goals(self) -> None:
        t = self.texts
        for position, (name, target, current, months, icon, color) in enumerate((
            (t["goal_emergency"], 30000, 14800, 12, "shield", "#10b981"),
            (t["goal_trip"], 8000, 2350, 8, "plane", "#0ea5e9"),
        )):
            target_value, current_value = self.money(target), self.money(current)
            self.session.add(
                Goal(
                    user_id=self.user.id,
                    workspace_id=self.workspace.id,
                    name=name,
                    target_amount=target_value,
                    current_amount=current_value,
                    initial_amount=Decimal("0.00"),
                    currency=self.currency,
                    target_amount_primary=target_value,
                    current_amount_primary=current_value,
                    target_date=_add_months(self.today, months),
                    tracking_type="manual",
                    status="active",
                    icon=icon,
                    color=color,
                    position=position,
                )
            )

    def asset(self) -> None:
        bought = self.start
        price = self.money(20000)
        asset = Asset(
            id=uuid.uuid4(),
            user_id=self.user.id,
            workspace_id=self.workspace.id,
            name=self.texts["asset"],
            type="investment",
            currency=self.currency,
            valuation_method="manual",
            purchase_date=bought,
            purchase_price=price,
            purchase_price_primary=price,
            source="manual",
        )
        self.session.add(asset)
        value = Decimal(price)
        for month in self.months():
            self.session.add(
                AssetValue(asset_id=asset.id, workspace_id=self.workspace.id, amount=value, date=month, source="manual")
            )
            value = (value * Decimal("1.0085")).quantize(_CENTS, rounding=ROUND_HALF_UP)


    def reserve(self, checking: Account) -> None:
        """A reserve (cofrinho) the bank keeps beside the checking balance, so
        the Accounts page lists one (ADR 0022). As a sync would, it is also an
        asset at the same amount, which is where net worth counts it (ADR 0151)."""
        amount = self.money(2350)
        self.session.add(
            AccountReservedBalance(
                workspace_id=self.workspace.id, account_id=checking.id, external_id="demo-reserve",
                name=self.texts["reserve"], currency=self.currency, amount=amount,
            )
        )
        asset = Asset(
            id=uuid.uuid4(), user_id=self.user.id, workspace_id=self.workspace.id,
            name=self.texts["reserve"], type="investment", currency=self.currency,
            valuation_method="manual", source="manual",
            external_metadata={"type": "FIXED_INCOME", "subtype": "RESERVE"},
        )
        self.session.add(asset)
        self.session.add(
            AssetValue(asset_id=asset.id, workspace_id=self.workspace.id, amount=amount, date=self.today, source="manual")
        )

    def consortium(self, checking: Account) -> None:
        """A consortium quota being paid off, its installment a bill linked to
        it (ADR 0091), so the Analysis tab's commitments (ADR 0134) have one:
        36 installments, 6 paid before the demo's history, 30 to come."""
        paid = self.money(900 * 6)
        asset = Asset(
            id=uuid.uuid4(), user_id=self.user.id, workspace_id=self.workspace.id,
            name=self.texts["consortium"], type="consortium", currency=self.currency,
            valuation_method="manual", purchase_date=self.start, purchase_price=paid,
            purchase_price_primary=paid, committed_amount=self.money(900 * 36), source="manual",
        )
        self.session.add(asset)
        self.session.add(
            AssetValue(asset_id=asset.id, workspace_id=self.workspace.id, amount=paid, date=self.today, source="manual")
        )
        bill = self.recurring(checking, self.texts["consortium_payment"], 900, "debit", "other", 20)
        bill.asset_id = asset.id
        # The six paid are before the demo's history: the bill starts with the next.
        bill.start_date = bill.next_occurrence
        bill.end_date = _on_day(_month_start(bill.next_occurrence, -29), 20)

    def fund(self, checking: Account) -> None:
        """A real estate fund that pays its income into the checking account
        every month, the ticker in the description as a broker writes it, so
        the holding has payouts and the Analysis tab a total return (ADR 0139)."""
        price = self.money(6000)
        asset = Asset(
            id=uuid.uuid4(), user_id=self.user.id, workspace_id=self.workspace.id,
            name=self.texts["fund"], type="stock", ticker="EXPL11", currency=self.currency,
            valuation_method="manual", purchase_date=self.start, purchase_price=price,
            purchase_price_primary=price, asset_class="reits_br", source="manual",
        )
        self.session.add(asset)
        # Income of its own, as a person files a broker's payouts: the
        # investments category is a transfer and "other" nets against spending.
        category = Category(
            id=uuid.uuid4(), user_id=self.user.id, workspace_id=self.workspace.id,
            group_id=self.income_group, name=self.texts["fund_category"], icon="trending-up", color="#10B981", is_income=True,
        )
        self.session.add(category)
        self.categories["fund_payouts"] = category.id
        value = Decimal(price)
        for index, month in enumerate(self.months()):
            self.session.add(
                AssetValue(asset_id=asset.id, workspace_id=self.workspace.id, amount=value, date=month, source="manual")
            )
            value = (value * Decimal("1.002")).quantize(_CENTS, rounding=ROUND_HALF_UP)
            when = _on_day(month, 14)
            if self.start < when <= self.today:
                # Fixed amounts: the random draws the rest of the demo makes stay as they were.
                payout = self.money(48 + index % 3)
                self.add(checking, when, self.texts["fund_payout"], payout, "credit", "fund_payouts")

    async def debts(self, checking: Account) -> None:
        """A car loan paid for two months and a short loan from family, so the
        Debts screen (ADR 0126) has one of each block and "Guardado no mês"
        shows the loan principal (ADR 0128).

        The car's installments leave the checking account, each split into
        principal and interest by the contract's own schedule, as the loan
        breakdown on a transaction does. The family loan has its opening
        balance only."""
        t = self.texts
        original = self.money(30000)
        rate = Decimal("1.29")
        first = _on_day(_month_start(self.today, 2), 15)
        opened = first - timedelta(days=25)
        car = self.account(
            t["car_loan"], "loan", 0,
            loan_kind="auto",
            loan_original_amount=original,
            loan_interest_rate=rate,
            loan_rate_period="monthly",
            loan_term_months=48,
            loan_first_payment_date=first,
            loan_amortization="price",
        )
        # The financed car is an asset too: without it the loan alone would halve the demo's net worth.
        price = self.money(36000)
        vehicle = Asset(
            id=uuid.uuid4(), user_id=self.user.id, workspace_id=self.workspace.id, name=t["car_asset"],
            type="vehicle", currency=self.currency, valuation_method="manual", purchase_date=opened,
            purchase_price=price, purchase_price_primary=price, source="manual",
        )
        self.session.add(vehicle)
        await self.session.flush()
        car.secured_asset_id = vehicle.id
        worth = Decimal(price)
        for month in [m for m in self.months() if m >= _month_start(opened, 0)] or [self.today]:
            self.session.add(AssetValue(asset_id=vehicle.id, workspace_id=self.workspace.id, amount=worth, date=month, source="manual"))
            worth = (worth * Decimal("0.995")).quantize(_CENTS, rounding=ROUND_HALF_UP)
        family = self.account(t["family_loan"], "loan", 0, loan_kind="other", loan_interest_rate=Decimal("0"))
        rows: list[Any] = [
            self._opening(car, opened, t["car_loan_opening"], original),
            self._opening(family, self.today - timedelta(days=9), t["family_loan_opening"], self.money(1500)),
        ]
        schedule = loan_schedule.build_schedule(
            principal=original, rate_percent=rate, rate_period="monthly", term_months=48,
            first_payment_date=first, method="price",
        )
        # The bill that pays the loan (ADR 0115): the payments belong to it.
        bill = self.recurring(checking, t["car_loan_payment"], 0, "debit", "other", 15)
        bill.loan_account_id = car.id
        bill.amount = schedule[0].payment
        bill.amount_primary = schedule[0].payment
        breakdowns: list[MortgagePaymentAllocation] = []
        for installment in schedule:
            if installment.due_date > self.today:
                break
            payment = self.add(
                checking, installment.due_date, t["car_loan_payment"], installment.payment, "debit", "other",
                payee=t["car_loan"], recurring_transaction_id=bill.id,
            )
            # run() already added self.rows to the session: this one goes with its breakdown.
            self.rows.remove(payment)
            rows.append(payment)
            entry = mortgage_service.principal_entry(car, self.user.id, payment, installment.principal)
            entry.id = uuid.uuid4()
            entry.amount_primary = installment.principal
            entry.fx_rate_used = Decimal("1")
            entry.is_read = True
            rows.append(entry)
            breakdowns.append(
                MortgagePaymentAllocation(
                    workspace_id=self.workspace.id,
                    payment_transaction_id=payment.id,
                    loan_account_id=car.id,
                    principal_amount=installment.principal,
                    interest_amount=installment.interest,
                    loan_transaction_id=entry.id,
                )
            )
        self.session.add_all(rows)
        # The breakdowns point at the payments and entries: they go in after them.
        await self.session.flush()
        self.session.add_all(breakdowns)

    def _opening(self, account: Account, when: date, description: str, amount: Decimal) -> Transaction:
        return Transaction(
            id=uuid.uuid4(), user_id=self.user.id, workspace_id=self.workspace.id, account_id=account.id,
            description=description, amount=amount, currency=self.currency, date=when, effective_date=when,
            type="debit", source="opening_balance", status="posted", amount_primary=amount,
            fx_rate_used=Decimal("1"), is_read=True,
        )


def _key_of(categories: dict[str, uuid.UUID], category_id: Optional[uuid.UUID]) -> Optional[str]:
    for key, value in categories.items():
        if value == category_id:
            return key
    return None


async def _seed(
    session: AsyncSession, user: User, workspace: Workspace, texts: dict, currency: str, scale: Decimal
) -> None:
    await _Seeder(session, user, workspace, texts, currency, scale).run()
