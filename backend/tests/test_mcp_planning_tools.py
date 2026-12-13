import uuid

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY, ToolInputError
from mcp_server.tool_modules import TOOL_MODULES

PLANNING_TOOLS = [
    "get_budget_report",
    "get_budget_category_detail",
    "get_income_consumption",
    "get_free_to_spend",
    "get_cash_plan",
    "get_installments",
    "get_card_bills",
    "get_card_recurring",
    "get_budget_suggestions",
    "get_budget_rollover_summary",
    "get_month_close",
    "get_category_statement",
    "get_getting_started",
]


@pytest_asyncio.fixture
async def ctx(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())


def test_planning_tools_registered_read_only():
    for name in PLANNING_TOOLS:
        assert name in REGISTRY, name
        assert not REGISTRY[name].is_proposal
        assert "read" in REGISTRY[name].tags


def test_budget_tools_follow_the_budgets_module():
    from app.services.module_service import ModuleId

    for name in (
        "get_budget_report",
        "get_budget_category_detail",
        "get_budget_suggestions",
        "get_budget_rollover_summary",
        "get_month_close",
    ):
        assert TOOL_MODULES[name] == ModuleId.BUDGETS


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,kwargs",
    [
        ("get_budget_report", {}),
        ("get_income_consumption", {}),
        ("get_free_to_spend", {}),
        ("get_cash_plan", {"months": 3}),
        ("get_installments", {}),
        ("get_card_bills", {}),
        ("get_card_recurring", {}),
        ("get_budget_suggestions", {}),
        ("get_budget_rollover_summary", {"month": "2026-11-15"}),
        ("get_month_close", {}),
        ("get_month_close", {"month": "2026-11-01"}),
        ("get_category_statement", {"month": "2026-11"}),
        ("get_getting_started", {}),
    ],
)
async def test_planning_tools_answer_in_an_empty_workspace(session, ctx, name, kwargs):
    result = await REGISTRY[name].handler(session=session, ctx=ctx, **kwargs)
    assert isinstance(result, dict)


@pytest.mark.asyncio
async def test_category_detail_unknown_category_and_bad_direction(session, ctx):
    handler = REGISTRY["get_budget_category_detail"].handler
    result = await handler(session=session, ctx=ctx, category_id=str(uuid.uuid4()))
    assert result == {"error": "category not found"}
    with pytest.raises(ToolInputError):
        await handler(session=session, ctx=ctx, category_id=str(uuid.uuid4()), direction="sideways")


@pytest.mark.asyncio
async def test_category_detail_of_a_real_category(session, ctx, test_categories):
    result = await REGISTRY["get_budget_category_detail"].handler(
        session=session, ctx=ctx, category_id=str(test_categories[0].id)
    )
    assert "error" not in result


@pytest.mark.asyncio
async def test_category_statement_rejects_bad_month(session, ctx):
    with pytest.raises(ToolInputError):
        await REGISTRY["get_category_statement"].handler(session=session, ctx=ctx, month="2026-13")


@pytest.mark.asyncio
async def test_list_transactions_says_who_filed_the_category(session, ctx, test_transactions):
    result = await REGISTRY["list_transactions"].handler(session=session, ctx=ctx, limit=5)
    assert result["items"], "fixture should provide transactions"
    for item in result["items"]:
        assert "category_source" in item and "category_rule_id" in item


@pytest.mark.asyncio
async def test_budget_suggestions_tell_what_comes_from_card_subscriptions(session, ctx, test_user, test_categories):
    from datetime import date, datetime, timezone
    from decimal import Decimal

    from app.core.app_clock import app_today
    from app.models.account import Account
    from app.models.transaction import Transaction

    card = Account(
        id=uuid.uuid4(), user_id=test_user.id, name="Card", type="credit_card", balance=Decimal("0"), currency="BRL"
    )
    session.add(card)
    first = app_today().replace(day=1)
    for back in range(1, 5):
        year, month = first.year, first.month - back
        while month < 1:
            year, month = year - 1, month + 12
        day = date(year, month, 5)
        session.add(Transaction(
            id=uuid.uuid4(), user_id=test_user.id, account_id=card.id, category_id=test_categories[0].id,
            description="NETFLIX.COM", amount=Decimal("44.90"), amount_primary=Decimal("44.90"), currency="BRL",
            date=day, effective_date=day, type="debit", source="sync", status="posted",
            created_at=datetime.now(timezone.utc),
        ))
    await session.commit()

    result = await REGISTRY["get_budget_suggestions"].handler(session=session, ctx=ctx)

    item = next(s for s in result["suggestions"] if s["category_id"] == str(test_categories[0].id))
    assert Decimal(str(item["subscriptions_amount"])) == Decimal("44.90")
    assert item["subscriptions_count"] == 1
    assert "subscriptions" in REGISTRY["get_budget_suggestions"].description


@pytest.mark.asyncio
async def test_free_to_spend_tool_reports_the_income_not_counted(session, ctx):
    result = await REGISTRY["get_free_to_spend"].handler(session=session, ctx=ctx)
    assert result["incoming"] == []
    assert "incoming_total" in result and result["free_with_incoming"] is None
    assert "incoming" in REGISTRY["get_free_to_spend"].description


@pytest.mark.asyncio
async def test_free_to_spend_tells_spending_from_what_went_into_assets(session, ctx):
    result = await REGISTRY["get_free_to_spend"].handler(session=session, ctx=ctx)
    assert "spent_so_far" in result and "committed_so_far" in result
    assert "committed_so_far" in REGISTRY["get_free_to_spend"].description


@pytest.mark.asyncio
async def test_income_consumption_tool_lists_the_months_new_installment_purchases(session, ctx):
    """ADR 0122: installments month by month, the month's new purchases apart."""
    result = await REGISTRY["get_income_consumption"].handler(session=session, ctx=ctx)
    assert "new_installments" in result
    description = REGISTRY["get_income_consumption"].description
    assert "new_installments" in description and "one installment in each month" in description
