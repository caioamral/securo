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
    "get_cash_plan_history",
    "get_cash_plan_daily",
    "get_installments",
    "get_card_bills",
    "get_card_recurring",
    "get_budget_suggestions",
    "get_budget_rollover_summary",
    "get_month_close",
    "get_category_statement",
    "get_money_map",
    "get_getting_started",
    "get_debt_overview",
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
        ("get_cash_plan_history", {"months": 3}),
        ("get_cash_plan_daily", {}),
        ("get_cash_plan_daily", {"date_from": "2020-01-01", "date_to": "2020-02-01"}),
        ("get_installments", {}),
        ("get_card_bills", {}),
        ("get_card_recurring", {}),
        ("get_budget_suggestions", {}),
        ("get_budget_rollover_summary", {"month": "2026-11-15"}),
        ("get_month_close", {}),
        ("get_month_close", {"month": "2026-11-01"}),
        ("get_category_statement", {"month": "2026-11"}),
        ("get_money_map", {}),
        ("get_money_map", {"group": "expenses", "key": "uncategorized"}),
        ("get_money_map", {"forecast": True}),
        ("get_money_map", {"forecast": True, "scope": "all"}),
        ("get_getting_started", {}),
        ("get_debt_overview", {}),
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
async def test_money_map_opens_a_node_and_refuses_what_it_cannot_read(session, ctx, test_transactions):
    from datetime import timedelta

    from app.core.app_clock import app_today

    handler = REGISTRY["get_money_map"].handler
    dates = {"date_from": (app_today() - timedelta(days=90)).isoformat(), "date_to": app_today().isoformat()}
    report = await handler(session=session, ctx=ctx, **dates)
    assert report["nodes"]
    for node in report["nodes"]:
        opened = await handler(session=session, ctx=ctx, group=node["group"], key=node["key"], **dates)
        assert opened["total"] == node["amount"]
        assert len(opened["transactions"]) == node["count"]
    for group_by in ("spending_type", "nature"):
        view = await handler(session=session, ctx=ctx, group_by=group_by, **dates)
        assert view["expenses"] == report["expenses"]
        [node, *_] = [n for n in view["nodes"] if n["group"] == "expenses"]
        category = node["categories"][0]
        opened = await handler(
            session=session, ctx=ctx, group="expenses", key=node["key"], category=category["key"], group_by=group_by,
            **dates,
        )
        assert opened["total"] == category["amount"]
    for bad in ({"group": "savings"}, {"key": "uncategorized"}, {"category": "uncategorized"}, {"group_by": "payee"}, {"scope": "others"},
                {"date_from": "2026-12-31", "date_to": "2026-01-01"}):
        with pytest.raises(ToolInputError):
            await handler(session=session, ctx=ctx, **bad)


@pytest.mark.asyncio
async def test_list_transactions_says_who_filed_the_category(session, ctx, test_transactions):
    result = await REGISTRY["list_transactions"].handler(session=session, ctx=ctx, limit=5)
    assert result["items"], "fixture should provide transactions"
    for item in result["items"]:
        assert "category_source" in item and "category_rule_id" in item


@pytest.mark.asyncio
async def test_budget_suggestions_tell_what_comes_from_card_subscriptions(
    session, ctx, test_user, test_categories, monkeypatch
):
    from datetime import date, datetime, timezone
    from decimal import Decimal

    from app.models.account import Account
    from app.models.transaction import Transaction

    card = Account(
        id=uuid.uuid4(), user_id=test_user.id, name="Card", type="credit_card", balance=Decimal("0"), currency="BRL"
    )
    session.add(card)
    # Frozen clock: a subscription runs for 45 days after its last charge, so the
    # real date made this test fail from the 21st of a month after a 30-day month.
    today = date(2026, 12, 15)
    monkeypatch.setattr("app.services.budget_service.app_today", lambda: today)
    monkeypatch.setattr("app.services.card_recurring_service.app_today", lambda: today)
    first = today.replace(day=1)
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
async def test_income_consumption_tells_the_spending_types_and_what_was_saved(
    session, ctx, test_user, test_workspace, test_account
):
    """ADR 0119: the tool returns each month by spending type, the essential
    cost and the cut potential, and what was set aside."""
    from datetime import datetime, timezone
    from decimal import Decimal

    from app.core.app_clock import app_today
    from app.models.category import Category
    from app.models.transaction import Transaction
    from app.services.loan_schedule import add_months

    def cat(name, **kw):
        return Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name=name, **kw)

    salary, rent, games = cat("Salário"), cat("Aluguel", spending_type="fixed"), cat("Jogos", spending_type="cuttable")
    invest = cat("Investimentos", treat_as_transfer=True, counts_as_saved=True)
    session.add_all([salary, rent, games, invest])
    shown = add_months(app_today().replace(day=1), -1)

    def tx(category, amount, day, kind="debit"):
        on = shown.replace(day=day)
        return Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=test_account.id,
            category_id=category.id, description=category.name.upper(), amount=Decimal(amount),
            amount_primary=Decimal(amount), currency="BRL", date=on, effective_date=on, type=kind,
            source="sync", status="posted", created_at=datetime.now(timezone.utc),
        )

    session.add_all([
        tx(salary, "8000.00", 5, "credit"), tx(rent, "2500.00", 6), tx(games, "200.00", 7), tx(invest, "1000.00", 8),
    ])
    await session.commit()

    result = await REGISTRY["get_income_consumption"].handler(session=session, ctx=ctx)

    month = next(m for m in result["months"] if m["month"] == shown.isoformat())
    assert Decimal(str(month["by_spending_type"]["fixed"])) == Decimal("2500.00")
    assert Decimal(str(month["by_spending_type"]["cuttable"])) == Decimal("200.00")
    assert Decimal(str(month["saved"])) == Decimal("1000.00")
    assert Decimal(str(result["spending_types"]["essential"])) == Decimal("2500.00")
    assert Decimal(str(result["spending_types"]["cut_potential"])) == Decimal("200.00")
    assert Decimal(str(result["saved"]["amount"])) == Decimal("1000.00")
    description = REGISTRY["get_income_consumption"].description
    assert "by_spending_type" in description and "emergency_months" in description


@pytest.mark.asyncio
async def test_free_to_spend_tells_spending_from_what_went_into_assets(session, ctx):
    result = await REGISTRY["get_free_to_spend"].handler(session=session, ctx=ctx)
    assert "spent_so_far" in result and "committed_so_far" in result
    assert "committed_so_far" in REGISTRY["get_free_to_spend"].description


@pytest.mark.asyncio
async def test_income_consumption_tool_lists_the_months_new_installment_purchases(session, ctx):
    """ADR 0125: installments month by month, the month's new purchases apart."""
    result = await REGISTRY["get_income_consumption"].handler(session=session, ctx=ctx)
    assert "new_installments" in result
    description = REGISTRY["get_income_consumption"].description
    assert "new_installments" in description and "one installment in each month" in description


@pytest.mark.asyncio
async def test_budget_tools_tell_the_spending_types_and_take_a_cut(session, ctx, test_user, test_workspace, test_account):
    """ADR 0123: the report carries subtotals by type and the suggestions take `cut`."""
    from datetime import datetime, timezone
    from decimal import Decimal

    from app.core.app_clock import app_today
    from app.models.category import Category
    from app.models.transaction import Transaction
    from app.services.loan_schedule import add_months

    games = Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Jogos", spending_type="cuttable")
    session.add(games)
    this_month = app_today().replace(day=1)
    for back in (1, 2, 3):
        on = add_months(this_month, -back).replace(day=10)
        session.add(Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=test_account.id,
            category_id=games.id, description="GAME", amount=Decimal("90.00"), amount_primary=Decimal("90.00"),
            currency="BRL", date=on, effective_date=on, type="debit", source="sync", status="posted",
            created_at=datetime.now(timezone.utc),
        ))
    await session.commit()

    report = await REGISTRY["get_budget_report"].handler(session=session, ctx=ctx, month=add_months(this_month, -1).isoformat())
    assert report["months"][0]["by_spending_type"][0]["spending_type"] == "cuttable"
    suggestions = await REGISTRY["get_budget_suggestions"].handler(session=session, ctx=ctx, cut=50)
    games_row = next(s for s in suggestions["suggestions"] if s["category_name"] == "Jogos")
    assert Decimal(str(games_row["cut_amount"])) == Decimal("50.00")
    assert Decimal(str(suggestions["cut"]["reached"])) == Decimal("50.00")
    assert "cut" in REGISTRY["get_budget_suggestions"].parameters["properties"]
    assert "by_spending_type" in REGISTRY["get_budget_report"].description


@pytest.mark.asyncio
async def test_income_consumption_tool_counts_the_loan_principal_as_saved(
    session, ctx, test_user, test_workspace, test_account
):
    """ADR 0128: the principal of a split loan payment is set aside, the payment stays consumption."""
    from datetime import datetime, timezone
    from decimal import Decimal

    from app.core.app_clock import app_today
    from app.models.account import Account
    from app.models.category import Category
    from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
    from app.models.transaction import Transaction
    from app.services.loan_schedule import add_months

    shown = add_months(app_today().replace(day=1), -1)
    loan = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Financiamento",
        type="loan", balance=Decimal("0"), currency="BRL",
    )
    housing = Category(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Financiamento",
        spending_type="fixed",
    )
    session.add(housing)
    on = shown.replace(day=10)
    payment = Transaction(
        category_id=housing.id,
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=test_account.id,
        description="PRESTACAO", amount=Decimal("2000.00"), amount_primary=Decimal("2000.00"), currency="BRL",
        date=on, effective_date=on, type="debit", source="sync", status="posted",
        created_at=datetime.now(timezone.utc),
    )
    session.add_all([loan, payment])
    await session.flush()
    session.add(MortgagePaymentAllocation(
        workspace_id=test_workspace.id, payment_transaction_id=payment.id, loan_account_id=loan.id,
        principal_amount=Decimal("700.00"), interest_amount=Decimal("1300.00"),
    ))
    await session.commit()

    result = await REGISTRY["get_income_consumption"].handler(session=session, ctx=ctx, month=shown.isoformat())

    month = next(m for m in result["months"] if m["month"] == shown.isoformat())
    assert Decimal(str(month["saved"])) == Decimal("700.00")
    assert Decimal(str(month["consumption"])) == Decimal("2000.00")
    assert Decimal(str(month["by_spending_type"]["fixed"])) == Decimal("2000.00")
    assert Decimal(str(result["saved"]["into_loans"])) == Decimal("700.00")
    assert "into_loans" in REGISTRY["get_income_consumption"].description


@pytest.mark.asyncio
async def test_cash_plan_daily_gives_rows_and_refuses_a_bad_range(session, ctx):
    handler = REGISTRY["get_cash_plan_daily"].handler
    result = await handler(session=session, ctx=ctx)
    assert result["columns"] == ["date", "balance", "inflow", "outflow"]
    assert result["rows"], "the next 90 days"
    with pytest.raises(ToolInputError):
        await handler(session=session, ctx=ctx, date_from="2026-05-02", date_to="2026-05-01")
    with pytest.raises(ToolInputError):
        await handler(session=session, ctx=ctx, date_from="2026-01-01", date_to="2028-01-01")


@pytest.mark.asyncio
async def test_the_planning_reads_count_only_the_persons_own_part(session, ctx, test_user, test_workspace, test_account, test_categories):
    """get_budget_report and get_income_consumption run the same services as
    the screens, so a purchase split with a person counts half (ADR 0173)."""
    from decimal import Decimal

    from app.models.group import Group, GroupMember
    from app.models.transaction import Transaction
    from app.models.transaction_split import TransactionSplit
    from app.core.app_clock import app_today

    today = app_today()
    tx = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=test_account.id,
        category_id=test_categories[0].id, description="MARKET", amount=Decimal("100.00"), currency="BRL",
        date=today.replace(day=1), type="debit", source="manual", status="posted",
        amount_primary=Decimal("100.00"), effective_date=today.replace(day=1),
    )
    group = Group(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="People")
    session.add_all([tx, group])
    await session.flush()
    me = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, name="Me", is_self=True)
    shay = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, name="Shay")
    session.add_all([me, shay])
    await session.flush()
    session.add_all([
        TransactionSplit(id=uuid.uuid4(), transaction_id=tx.id, workspace_id=test_workspace.id,
                         group_member_id=member.id, share_amount=Decimal("50.00"))
        for member in (me, shay)
    ])
    await session.commit()

    report = await REGISTRY["get_budget_report"].handler(session=session, ctx=ctx)
    actuals = [
        Decimal(str(line["actual"])) for month in report["months"] for line in month["lines"]
        if line["category_name"] == test_categories[0].name
    ]
    assert actuals and actuals[-1] == Decimal("50.00")


@pytest.mark.asyncio
async def test_the_cash_tools_give_each_months_result_without_the_screens_day_line(session, ctx):
    """ADR 0219."""
    plan = await REGISTRY["get_cash_plan"].handler(session=session, ctx=ctx, months=2)
    history = await REGISTRY["get_cash_plan_history"].handler(session=session, ctx=ctx, months=2)

    assert "balances_ahead" not in plan and "balances" not in history
    for month in [*plan["months"], *history["months"]]:
        assert "result" in month and "moved" in month


@pytest.mark.asyncio
async def test_money_map_to_the_end_of_the_month_reaches_the_cash_plan(session, ctx, test_transactions):
    from decimal import Decimal

    handler = REGISTRY["get_money_map"].handler
    report = await handler(session=session, ctx=ctx, forecast=True)
    plan = await REGISTRY["get_cash_plan"].handler(session=session, ctx=ctx, months=2)

    ahead = report["forecast"]
    assert ahead["cash_result"] == plan["months"][0]["result"]
    steps = sum((Decimal(str(line["amount"])) for line in ahead["bridge"]), Decimal("0"))
    assert Decimal(str(report["result"])) + steps == Decimal(str(ahead["cash_result"]))
    for node in report["nodes"]:
        opened = await handler(session=session, ctx=ctx, group=node["group"], key=node["key"], forecast=True)
        assert opened["total"] == node["amount"]
    with pytest.raises(ToolInputError):
        await handler(session=session, ctx=ctx, forecast=True, date_from="2020-01-01")


@pytest.mark.asyncio
async def test_money_map_with_the_people_opens_a_persons_node(session, ctx, test_transactions):
    from datetime import timedelta
    from decimal import Decimal

    from app.core.app_clock import app_today
    from app.models.group import Group, GroupMember
    from app.models.transaction_split import TransactionSplit

    bought = next(tx for tx in test_transactions if tx.type == "debit" and tx.date <= app_today())
    group = Group(user_id=ctx.user_id, workspace_id=ctx.workspace_id, name="People")
    session.add(group)
    await session.flush()
    ana = GroupMember(group_id=group.id, workspace_id=ctx.workspace_id, name="Ana")
    session.add(ana)
    await session.flush()
    session.add(TransactionSplit(
        transaction_id=bought.id, workspace_id=ctx.workspace_id, group_member_id=ana.id, share_amount=Decimal("5.00")
    ))
    await session.commit()

    handler = REGISTRY["get_money_map"].handler
    dates = {"date_from": (app_today() - timedelta(days=90)).isoformat(), "date_to": app_today().isoformat()}
    report = await handler(session=session, ctx=ctx, scope="all", **dates)
    [node] = [n for n in report["nodes"] if n["group"] == "advanced"]
    assert (node["name"], Decimal(str(node["amount"]))) == ("Ana", Decimal("5.00"))
    opened = await handler(session=session, ctx=ctx, scope="all", group="advanced", key=node["key"], **dates)
    assert [t["transaction_id"] for t in opened["transactions"]] == [str(bought.id)]
