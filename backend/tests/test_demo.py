"""The public demo (ADR 0101): a throwaway account per visitor, held to its routes."""
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.api.demo import router as demo_router
from app.core.auth import get_jwt_strategy
from app.core.config import get_settings
from app.core.database import get_async_session
from app.core.demo_guard import DemoGuardMiddleware, allows, demo_subject
from app.main import app
from app.models.account import Account
from app.models.budget import Budget
from app.models.group import Group
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace
from app.services import demo_service, module_service
from tests.conftest import override_get_async_session


@pytest_asyncio.fixture
async def demo(session, test_superuser):
    """A demo opened on an instance that has its administrator."""
    return await demo_service.start(session, "pt-BR")


@pytest_asyncio.fixture
async def demo_client():
    """The app as an instance with DEMO_ENABLED on serves it: behind the guard."""
    transport = ASGITransport(app=DemoGuardMiddleware(app))
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


def _headers(demo) -> dict:
    token = get_jwt_strategy().write_demo_token(demo.user, 3600)
    return {"Authorization": f"Bearer {token}", "X-Workspace-Id": str(demo.workspace.id)}


# --- the service -------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_demo_has_a_debt_of_each_kind(session, demo):
    """The Debts screen (ADR 0126) is not empty: a car loan with interest, a
    family loan without, and the card's bill and installments."""
    from app.services.debt_overview_service import build_debt_overview

    result = await build_debt_overview(session, demo.workspace.id)

    [car] = result.with_interest
    assert car.kind == "loan" and car.monthly_payment and car.payoff_date
    kinds = {i.kind for i in result.without_interest}
    assert "loan" in kinds and "installments" in kinds
    family = next(i for i in result.without_interest if i.kind == "loan")
    assert family.open_since is not None and family.interest_rate == 0


@pytest.mark.asyncio
async def test_the_demo_fund_has_its_payouts_linked(session, demo):
    """The fund's monthly income reaches it as a sync would link it (ADR 0139)."""
    from app.services.asset_income_service import build_incomes

    result = await build_incomes(session, demo.workspace.id, "BRL", start=demo_service.app_today().replace(year=2000))
    [fund] = result.by_asset
    assert fund.ticker == "EXPL11"
    assert fund.count >= 3 and fund.total > 0
    assert {item.kind for item in result.items} == {"income"}


@pytest.mark.asyncio
async def test_the_demo_checking_has_a_reserve_that_is_also_an_asset(session, demo):
    """The Accounts page's reserves block is not empty (ADR 0022), and the
    reserve is an asset at the same amount, as a sync makes it (ADR 0151)."""
    from app.models.account_reserved_balance import AccountReservedBalance
    from app.models.asset import Asset
    from app.services.portfolio_performance_service import is_reserve

    [reserve] = (
        await session.execute(
            select(AccountReservedBalance).where(AccountReservedBalance.workspace_id == demo.workspace.id)
        )
    ).scalars().all()
    account = await session.get(Account, reserve.account_id)
    assert account.type == "checking" and reserve.amount > 0
    assets = (await session.execute(select(Asset).where(Asset.workspace_id == demo.workspace.id))).scalars().all()
    [asset] = [a for a in assets if is_reserve(a)]
    assert asset.name == reserve.name


@pytest.mark.asyncio
async def test_start_seeds_a_demo_workspace(session, demo):
    user, workspace = demo.user, demo.workspace
    assert user.is_demo and not user.is_superuser
    assert user.password_set_at is None
    assert workspace.is_demo
    assert workspace.onboarding and workspace.onboarding.get("skipped")
    assert "import" not in module_service.resolve_modules(workspace)
    assert "invoices" not in module_service.resolve_modules(workspace)

    accounts = (await session.scalars(select(Account).where(Account.workspace_id == workspace.id))).all()
    assert {a.type for a in accounts} == {"checking", "savings", "credit_card", "loan"}
    count = await session.scalar(
        select(func.count(Transaction.id)).where(Transaction.workspace_id == workspace.id)
    )
    assert count > 150
    installments = await session.scalar(
        select(func.count(Transaction.id)).where(
            Transaction.workspace_id == workspace.id, Transaction.total_installments == 10
        )
    )
    assert installments == 10
    assert await session.scalar(
        select(func.count(RecurringTransaction.id)).where(RecurringTransaction.workspace_id == workspace.id)
    ) == 9  # the consortium's installment among them (ADR 0134)
    assert await session.scalar(
        select(func.count(Budget.id)).where(Budget.workspace_id == workspace.id)
    ) >= 6


@pytest.mark.asyncio
async def test_every_visitor_starts_from_the_same_data(session, test_superuser):
    first = await demo_service.start(session, "pt-BR")
    second = await demo_service.start(session, "pt-BR")

    async def amounts(workspace_id):
        rows = await session.execute(
            select(Transaction.description, Transaction.amount, Transaction.date)
            .where(Transaction.workspace_id == workspace_id)
            .order_by(Transaction.date, Transaction.description, Transaction.amount)
        )
        return rows.all()

    assert await amounts(first.workspace.id) == await amounts(second.workspace.id)
    assert first.user.email != second.user.email


@pytest.mark.asyncio
async def test_english_demo_is_in_dollars(session, test_superuser):
    demo = await demo_service.start(session, "en")
    assert demo.user.primary_currency == "USD"
    assert demo.workspace.name == "Demo"


@pytest.mark.asyncio
async def test_demo_defaults_to_portuguese_and_reais(session, test_superuser):
    demo = await demo_service.start(session)
    assert demo.user.primary_currency == "BRL"
    assert (demo.user.preferences or {}).get("language") == "pt-BR"
    assert demo.workspace.name == "Demonstração"


@pytest.mark.asyncio
async def test_no_demo_before_the_instance_is_set_up(session, clean_db):
    with pytest.raises(demo_service.DemoUnavailable) as raised:
        await demo_service.start(session)
    assert raised.value.code == "not_set_up"


@pytest.mark.asyncio
async def test_demo_refused_when_full(session, test_superuser, monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_max_sessions", 1)
    await demo_service.start(session)
    with pytest.raises(demo_service.DemoUnavailable) as raised:
        await demo_service.start(session)
    assert raised.value.code == "full"


@pytest.mark.asyncio
async def test_only_expired_demos_are_purged(session, demo, test_superuser):
    # What is left of the account is checked on PostgreSQL
    # (test_demo_postgres.py): SQLite runs no cascades.
    later = await demo_service.start(session)
    demo.user.demo_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await session.commit()

    assert await demo_service.purge_expired(session) == 1
    assert await session.scalar(select(func.count(Workspace.id)).where(Workspace.id == demo.workspace.id)) == 0
    assert await session.scalar(select(func.count(Workspace.id)).where(Workspace.id == later.workspace.id)) == 1
    assert await session.get(User, test_superuser.id) is not None


@pytest.mark.asyncio
async def test_demo_accounts_do_not_count_as_set_up(client, session, demo):
    await session.delete(await session.get(User, (await session.scalars(
        select(User.id).where(User.is_superuser.is_(True))
    )).first()))
    await session.commit()
    response = await client.get("/api/setup/status")
    assert response.json() == {"has_users": False}


# --- the door ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_session_route_answers_a_demo_token(test_superuser):
    door = FastAPI()
    door.include_router(demo_router)
    door.dependency_overrides[get_async_session] = override_get_async_session
    async with AsyncClient(transport=ASGITransport(app=door), base_url="http://test") as ac:
        response = await ac.post("/api/demo/session", json={"language": "pt-BR"})
    assert response.status_code == 200
    token = response.json()["access_token"]
    assert demo_subject(f"Bearer {token}") is not None


def test_a_normal_session_is_not_a_demo(test_user):
    token = get_jwt_strategy().write_token_under(test_user, None)
    assert demo_subject(f"Bearer {token}") is None
    assert demo_subject("Bearer not-a-token") is None
    assert demo_subject(None) is None


# --- the guard ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/dashboard/summary"),
        ("POST", "/api/transactions"),
        ("PATCH", "/api/transactions/abc"),
        ("POST", "/api/budgets"),
        ("GET", "/api/reports/cashflow"),
        ("POST", "/api/goals"),
        ("GET", "/api/users/me"),
        ("PATCH", "/api/users/me"),
        ("GET", "/api/workspaces"),
        ("GET", "/api/assets/performance"),
        ("GET", "/api/admin/date-format"),
        ("GET", "/api/connections"),
    ],
)
def test_guard_lets_the_everyday_pages_through(method, path):
    assert allows(method, path)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/transactions/import"),
        ("POST", "/api/transactions/import/preview"),
        ("POST", "/api/transactions/abc/attachments"),
        ("POST", "/api/connections"),
        ("POST", "/api/connections/abc/sync"),
        ("GET", "/api/connections/abc/accounts"),
        ("PATCH", "/api/admin/date-format"),
        ("GET", "/api/backups"),
        ("GET", "/api/export/transactions"),
        ("GET", "/api/admin/users"),
        ("POST", "/api/access-tokens"),
        ("POST", "/api/auth/2fa/setup"),
        ("GET", "/api/auth/passkeys"),
        ("POST", "/api/workspaces"),
        ("PATCH", "/api/workspaces/abc"),
        ("POST", "/api/workspaces/abc/invitations"),
        ("GET", "/api/users/lookup"),
        ("GET", "/api/agents"),
        ("POST", "/api/document-ai/extractions"),
        ("GET", "/api/plugins"),
        ("POST", "/api/assets/refresh-prices"),
        ("GET", "/api/assets/market/search"),
        ("PUT", "/api/notifications/preferences/kind/email"),
        ("POST", "/api/rules/import"),
        ("GET", "/api/operator/accounts"),
    ],
)
def test_guard_refuses_what_a_demo_must_not_reach(method, path):
    assert not allows(method, path)


@pytest.mark.asyncio
async def test_demo_token_reaches_its_pages_and_nothing_else(demo_client, demo):
    headers = _headers(demo)
    assert (await demo_client.get("/api/accounts", headers=headers)).status_code == 200
    refused = await demo_client.get("/api/admin/users", headers=headers)
    assert refused.status_code == 403
    assert (await demo_client.post("/api/connections", headers=headers, json={})).status_code == 403
    me = await demo_client.get("/api/users/me", headers=headers)
    assert me.json()["is_demo"] is True


@pytest.mark.asyncio
async def test_demo_can_record_a_transaction(demo_client, session, demo):
    headers = _headers(demo)
    account = (await session.scalars(
        select(Account).where(Account.workspace_id == demo.workspace.id, Account.type == "checking")
    )).one()
    response = await demo_client.post(
        "/api/transactions",
        headers=headers,
        json={
            "account_id": str(account.id),
            "description": "Café",
            "amount": "12.50",
            "date": datetime.now(timezone.utc).date().isoformat(),
            "type": "debit",
        },
    )
    assert response.status_code in (200, 201), response.text


@pytest.mark.asyncio
async def test_demo_writes_have_a_ceiling(demo_client, demo, _mock_redis):
    _mock_redis.pipeline().execute.return_value = [0, 10_000, True, True]
    response = await demo_client.post("/api/budgets", headers=_headers(demo), json={})
    assert response.status_code == 429


@pytest.mark.asyncio
async def test_demo_account_keeps_address_password_and_currency(demo_client, demo):
    headers = _headers(demo)
    for body in (
        {"email": "someone@example.org"},
        {"password": "another-pass-123"},
        {"preferences": {**demo.user.preferences, "currency_display": "EUR"}},
    ):
        response = await demo_client.patch("/api/users/me", headers=headers, json=body)
        assert response.status_code == 403, body
    language = await demo_client.patch(
        "/api/users/me", headers=headers, json={"preferences": {**demo.user.preferences, "language": "en"}}
    )
    assert language.status_code == 200


@pytest.mark.asyncio
async def test_demo_group_members_never_link_to_real_accounts(demo_client, session, demo, test_superuser):
    headers = _headers(demo)
    group = await demo_client.post("/api/groups", headers=headers, json={"name": "Viagem", "default_currency": "BRL"})
    assert group.status_code in (200, 201), group.text
    group_id = group.json()["id"]
    member = await demo_client.post(
        f"/api/groups/{group_id}/members",
        headers=headers,
        json={"name": "Admin", "email": test_superuser.email, "linked_user_id": str(test_superuser.id)},
    )
    assert member.status_code in (200, 201), member.text
    assert member.json().get("linked_user_id") is None
    assert await session.get(Group, uuid.UUID(group_id)) is not None


@pytest.mark.asyncio
async def test_admin_user_list_leaves_demo_visitors_out(client, admin_auth_headers, demo):
    response = await client.get("/api/admin/users", headers=admin_auth_headers)
    assert response.status_code == 200
    emails = [u["email"] for u in response.json()["items"]]
    assert demo.user.email not in emails


def test_demo_amounts_are_exact():
    seeder = demo_service._Seeder.__new__(demo_service._Seeder)
    seeder.scale = Decimal("0.4")
    assert seeder.money(119.90) == Decimal("47.96")


@pytest.mark.asyncio
async def test_demo_leaves_a_few_rows_for_the_tour_to_hand_back(session, demo):
    """The tour says how many the rules left to sort by hand; it must be true."""
    left = await session.scalar(
        select(func.count(Transaction.id)).where(
            Transaction.workspace_id == demo.workspace.id,
            Transaction.category_id.is_(None),
            Transaction.source.notin_(("opening_balance", "mortgage_principal")),
        )
    )
    assert left == 5


@pytest.mark.asyncio
async def test_the_car_loan_has_paid_installments_split_into_principal_and_interest(session, demo):
    """"Guardado no mês" (ADR 0128) shows the principal of a split loan payment,
    so the demo's car loan has paid installments with their breakdown."""
    from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
    from app.services.income_consumption_service import build_income_consumption

    allocations = (
        await session.scalars(
            select(MortgagePaymentAllocation).where(MortgagePaymentAllocation.workspace_id == demo.workspace.id)
        )
    ).all()
    assert len(allocations) >= 2
    for allocation in allocations:
        payment = await session.get(Transaction, allocation.payment_transaction_id)
        assert payment is not None and payment.type == "debit" and payment.status == "posted"
        assert allocation.principal_amount > 0 and allocation.interest_amount > 0
        assert allocation.principal_amount + allocation.interest_amount == payment.amount
        entry = await session.get(Transaction, allocation.loan_transaction_id)
        assert entry is not None and entry.amount == allocation.principal_amount
        assert entry.source == "mortgage_principal" and entry.exclude_from_pnl

    from app.core.app_clock import app_today

    last_month = (app_today().replace(day=1) - timedelta(days=1)).replace(day=1)
    result = await build_income_consumption(session, demo.workspace.id, last_month)
    assert result.saved is not None and result.saved.into_loans > 0
