"""Read tools for the planning screens: the debts overview, the budget report, income against
consumption, free to spend, the cash plan, installments, card bills, card
subscriptions, budget suggestions, rollover, month close, category statement,
the money map.

Each one calls the same service its HTTP route calls, so the assistant sees
what the screen shows (ADR 0081, 0082, 0085, 0086, 0102, 0105, 0107).
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any, cast, get_args

from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.user import User
from app.schemas.forecast import CashPlanDaily
from app.schemas.money_map import MoneyMapGroup, MoneyMapGroupBy, MoneyMapScope
from app.services import (
    budget_report_service,
    budget_service,
    card_bill_report_service,
    card_recurring_service,
    cash_plan_history_service,
    cash_plan_service,
    category_statement_service,
    recurring_scope_service,
    debt_overview_service,
    free_to_spend_service,
    getting_started_service,
    income_consumption_service,
    installment_overview_service,
    money_map_service,
    month_close_service,
    number_history_service,
    onboarding_trail_service,
)
from mcp_server.auth import CallContext
from mcp_server.registry import ToolInputError, tool
from mcp_server.tools._helpers import parse_date, parse_uuid, resolve_workspace_id

_MONTH = {"type": "string", "format": "date", "description": "Any date inside the month (YYYY-MM-DD)"}


def _out(value: Any) -> dict[str, Any]:
    return jsonable_encoder(value)


@tool(
    name="get_budget_report",
    description=(
        "The Budget vs. actual screen: for each category its budget, what was done (accounts and card apart), "
        "the usual amount from earlier closed months and how it was paid lately. Each spending line carries its "
        "category's `spending_type` (fixed, essential_variable, reducible, cuttable) and each month "
        "`by_spending_type`: budget, actual in the budgeted categories and unbudgeted spending per type, which "
        "add up to the month's outflow totals. They follow the category, as the budget does; "
        "`own_spending_types` counts the month's spending with a type of its own, which they do not read. "
        "Use `months` for a longer "
        "window ending in `month`. Only the person's own part counts: what was split with someone, or paid "
        "back by them, is left out (ADR 0173). `settlements` is the block \"Settlements with people\" over the same "
        "months (ADR 0177): per person `months` with `expected` (what the splits of their window add up to; the "
        "cash plan's projection when the pay day is ahead; null for a person with no pay day), `received` (what "
        "they paid back that month; null in a month ahead), `paid` (what the user paid them that month, the other "
        "direction, ADR 0201; it does not change `still_missing`) and `still_missing` (the account of the last month "
        "shown: what was expected in it less what they paid in it, never below zero; all they owe now for a person with no pay day). For one category's detail use get_budget_category_detail."
    ),
    parameters={
        "type": "object",
        "properties": {
            "month": {**_MONTH, "description": "Last month of the window; default the current month"},
            "months": {"type": "integer", "minimum": 1, "maximum": 12, "default": 1},
        },
        "additionalProperties": False,
    },
    tags=["read", "budgets", "reports"],
)
async def get_budget_report(
    *, session: AsyncSession, ctx: CallContext, month: str | None = None, months: int = 1
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    rep = await budget_report_service.build_budget_report(
        session, ws_id, month=parse_date(month), months=int(months)
    )
    return _out(rep)


@tool(
    name="get_budget_category_detail",
    description=(
        "One category of the budget report opened: where its budget came from, the recurring transactions and "
        "the subscriptions found on the cards it expected and whether they arrived (a card subscription has no "
        "recurring_id, a `key` instead), the transactions behind the actual, and the months before. For a "
        "category that keeps money in and out apart, pass direction."
    ),
    parameters={
        "type": "object",
        "properties": {
            "category_id": {"type": "string", "format": "uuid"},
            "month": _MONTH,
            "direction": {"type": "string", "enum": ["inflow", "outflow"]},
        },
        "required": ["category_id"],
        "additionalProperties": False,
    },
    tags=["read", "budgets", "reports"],
)
async def get_budget_category_detail(
    *,
    session: AsyncSession,
    ctx: CallContext,
    category_id: str,
    month: str | None = None,
    direction: str | None = None,
) -> dict[str, Any]:
    if direction is not None and direction not in ("inflow", "outflow"):
        raise ToolInputError("direction must be inflow or outflow")
    ws_id = await resolve_workspace_id(session, ctx)
    cid = parse_uuid(category_id)
    if cid is None:
        raise ToolInputError("category_id is required")
    kwargs: dict[str, Any] = {"month": parse_date(month)}
    if direction:
        from app.schemas.forecast import FlowDirectionEnum

        kwargs["direction"] = FlowDirectionEnum(direction)
    try:
        detail = await budget_report_service.build_category_detail(session, ws_id, cid, **kwargs)
    except budget_report_service.CategoryNotFound:
        return {"error": "category not found"}
    return _out(detail)


@tool(
    name="get_income_consumption",
    description=(
        "Income against consumption: the savings rate, the month against the average, the net's trend, the "
        "months that weigh most, and the card bills still to pay from what was consumed. Only the person's own "
        "part counts: the share of a purchase split with someone, and the part of a Pix that paid someone back, "
        "are left out (ADR 0173). A purchase in "
        "installments counts one installment in each month, in that installment's spending type; "
        "`new_installments` lists the month's new installment purchases with what they commit whole and what "
        "is left for the months after. A category that keeps money in and out apart counts its inflows as "
        "income and its outflows as consumption. `bridge.total` is the next bills only; "
        "`bridge.later_installments` (not consumed yet) is apart. Each month splits "
        "its consumption by spending type, a transaction's own type over its category's "
        "(`by_spending_type`: fixed, essential_variable, "
        "reducible, cuttable, untyped; they add up to the consumption) and says what was set aside "
        "(`saved`: into savings accounts, categories that count as saved, payments into assets and "
        "the principal of loan payments split into principal and interest, net of what came back; "
        "not consumption; the loan payment itself stays consumption). `spending_types` gives the essential cost of living (fixed plus "
        "essential variable), the cut potential (reducible plus cuttable), their averages over the closed "
        "months before, the untyped share, and `emergency_months`: how many months of the average essential "
        "cost the liquid accounts cover today. `saved` sums what was set aside (`into_assets` and `into_loans` are parts of it). Default month is the last "
        "closed one. `scope` says whose part is read (ADR 0178): `mine` (default), `all` (the whole rows, "
        "so the savings rate mixes what others paid back) or `others` (only what is someone else's: no income "
        "and nothing saved)."
    ),
    parameters={
        "type": "object",
        "properties": {"month": _MONTH, "scope": {"type": "string", "enum": ["mine", "all", "others"], "default": "mine"}},
        "additionalProperties": False,
    },
    tags=["read", "reports"],
)
async def get_income_consumption(
    *, session: AsyncSession, ctx: CallContext, month: str | None = None, scope: str = "mine"
) -> dict[str, Any]:
    if scope not in ("mine", "all", "others"):
        raise ToolInputError("scope must be mine, all or others")
    ws_id = await resolve_workspace_id(session, ctx)
    return _out(
        await income_consumption_service.build_income_consumption(
            session, ws_id, month=parse_date(month), scope=scope  # type: ignore[arg-type]
        )
    )


@tool(
    name="get_debt_overview",
    description=(
        "Everything owed, as the Debts screen shows it, in the workspace currency. `with_interest`: loans "
        "with a rate (or with no terms entered, see `missing_terms`), a card whose recent bill charged "
        "interest (`revolving`) and a checking account below zero (`overdraft`). `without_interest`: what "
        "each card holds today to pay on its bills (`card_bill`), installments not yet charged "
        "(`installments`) and zero-rate loans (an informal loan from a person; `open_since` is the day it "
        "was taken). `contracts`: assets still being paid off under a contract, a property off-plan, a "
        "consortium quota or a fund's committed capital (`contract`): debt though no interest is charged, `balance` what the linked bills "
        "still pay plus `unscheduled` (the part of the contract no bill schedules yet), or what the contract "
        "says is left when a bill has no end (`open_ended`); `balance_unknown` when neither is known; "
        "`monthly_payment` its monthly bills, `next_payment` and `next_payment_date` the next one (a yearly "
        "call too), `due_next_30_days` what it pays in the next 30 days. These are not in net worth as a liability: the asset is "
        "valued at what was paid. `summary`: total_debt (with interest plus contracts), total_contracts, "
        "total_commitments, monthly_cost (loan payments, what the contracts pay in the next 30 days and next month's "
        "card installments; `monthly_cost_parts` lists it item by item, by group loans, contracts or installments, "
        "and adds up to it), income_share (monthly_cost over the average income of "
        "the last closed months), interest paid in the last 12 months and expected in the next 12, and "
        "debt_free_on. Card and overdraft interest is read from charge descriptions, so it is an estimate. "
        "`scope` says whose part: all (default), mine or others. Only installment purchases split with people "
        "have an owner (`mine_balance`, `others_balance` and `others` on them, whatever the scope); loans, cards, "
        "overdrafts and contracts are the person's own, so `others` shows none of them. `income_share` always "
        "reads the person's own part of the cost."
    ),
    parameters={
        "type": "object",
        "properties": {
            "scope": {"type": "string", "enum": ["all", "mine", "others"], "default": "all"},
        },
        "additionalProperties": False,
    },
    tags=["read", "forecast", "reports", "accounts"],
)
async def get_debt_overview(*, session: AsyncSession, ctx: CallContext, scope: str = "all") -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    return _out(await debt_overview_service.build_debt_overview(session, ws_id, scope=_scope(scope)))


@tool(
    name="get_free_to_spend",
    description=(
        "What is free to spend until the end of the month: the money in the accounts less the card bills due, "
        "the commitments still to come and the goals' monthly reserve (cash basis). Income still to come "
        "by the month's end is not added: it is listed in `incoming` with `free_with_incoming` (free plus "
        "it), so a negative `free` can be read next to what is expected to arrive. `spent_so_far` is the "
        "month's spending up to today (card bills paid and spending categories); money moved to investments "
        "or between one's own accounts is not in it, and what was paid into an asset (a consortium, a "
        "property's installments) is `committed_so_far`, apart. What people you split with owe you counts as "
        "income to come only when the person has a day they pay (`incoming`); a person with no day is in "
        "`awaiting`, outside every number."
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    tags=["read", "forecast", "reports"],
)
async def get_free_to_spend(*, session: AsyncSession, ctx: CallContext) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    return _out(await free_to_spend_service.build_free_to_spend(session, ws_id, ctx.user_id))


@tool(
    name="get_cash_plan",
    description=(
        "The money in the accounts day by day and month by month for the coming months, card bills on their "
        "due dates, with what is expected in and out. Each month has its `result` (all that came in less all "
        "that goes out, done and still to come) and `moved`, the part of it from or to investments and other "
        "transfer categories. A person you split with who owes you and has a day they "
        "pay (`pays_on_day` in list_groups) is an income on every such day in the period, one per month: what "
        "was dated between their previous cutoff and this one (`charges_until_day`, the day their bill "
        "closes; without it, up to the day they pay; with `charges_by_card_bill`, what is on the card "
        "bills closed by the day they pay, a purchase moved to the next bill included), less what they already paid, so the installments "
        "already registered fall on their own months and a purchase not yet registered is not projected; one with no "
        "day is in `receivables_without_date`, outside the projection."
    ),
    parameters={
        "type": "object",
        "properties": {"months": {"type": "integer", "minimum": 1, "maximum": 36, "default": 6}},
        "additionalProperties": False,
    },
    tags=["read", "forecast", "reports"],
)
async def get_cash_plan(*, session: AsyncSession, ctx: CallContext, months: int = 6) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    out = _out(await cash_plan_service.build_cash_plan(session, ws_id, months=int(months)))
    out.pop("balances_ahead", None)  # the screen's line; get_cash_plan_daily gives every day
    return out


@tool(
    name="get_cash_plan_history",
    description=(
        "The Cash screen looking back: for each of the months before this one, the money in the accounts at the "
        "start and at the end, what came in and what went out (moves between one's own accounts are neither), the "
        "month's `result` (end less start), `moved` (the part from or to investments and other transfer categories) "
        "and the part that was spending. Months back, up to 36, the current month not counted."
    ),
    parameters={
        "type": "object",
        "properties": {"months": {"type": "integer", "minimum": 1, "maximum": 36, "default": 6}},
        "additionalProperties": False,
    },
    tags=["read", "forecast", "reports"],
)
async def get_cash_plan_history(*, session: AsyncSession, ctx: CallContext, months: int = 6) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    history = await cash_plan_history_service.build_cash_plan_history(session, ws_id, months=int(months))
    out = _out(history)
    out.pop("balances", None)  # the screen's line; get_cash_plan_daily gives every day
    for row in out.get("months", []):
        row.pop("lines", None)  # the month's categories stay on the screen; the tool keeps the payload small
    return out


@tool(
    name="get_cash_plan_daily",
    description=(
        "The money in the accounts day by day, from date_from to date_to (YYYY-MM-DD, at most 400 days; default "
        "today to 90 days ahead). Days before today are what the accounts held (inflow and outflow are the day's "
        "net movement); days after are the Cash screen's projection, with the day's expected in and out. Each row "
        "is [date, balance, inflow, outflow]. get_cash_plan has the months, the bills and the agenda."
    ),
    parameters={
        "type": "object",
        "properties": {
            "date_from": {"type": "string", "description": "First day, YYYY-MM-DD. Default today."},
            "date_to": {"type": "string", "description": "Last day, YYYY-MM-DD. Default 90 days after date_from."},
        },
        "additionalProperties": False,
    },
    tags=["read", "forecast", "reports"],
)
async def get_cash_plan_daily(
    *, session: AsyncSession, ctx: CallContext, date_from: str | None = None, date_to: str | None = None
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    today = app_today()
    start = parse_date(date_from) or today
    end = parse_date(date_to) or start + timedelta(days=90)
    if end < start:
        raise ToolInputError("date_to is before date_from")
    if (end - start).days > 400:
        raise ToolInputError("The range is at most 400 days")
    rows: list[CashPlanDaily] = []
    currency = ""
    month_start = today.replace(day=1)
    if start < month_start:
        back = (today.year - start.year) * 12 + today.month - start.month
        history = await cash_plan_history_service.build_cash_plan_history(
            session, ws_id, months=max(1, min(back, 36)), with_daily=True
        )
        currency = history.currency
        rows += [d for d in history.daily if start <= d.date <= end]
    if start < today and end >= month_start:
        # The month under way, up to yesterday, from the accounts' own history.
        so_far = await cash_plan_service.build_cash_plan(session, ws_id, months=1)
        currency = so_far.currency
        rows += [
            CashPlanDaily(date=d.date, balance=d.balance, inflow=Decimal("0"), outflow=Decimal("0"))
            for d in so_far.days
            if d.actual and month_start <= d.date < today and start <= d.date <= end
        ]
    if end >= today:
        ahead = (end.year - today.year) * 12 + end.month - today.month + 1
        plan = await cash_plan_service.build_cash_plan(session, ws_id, months=max(1, min(ahead, 36)), with_daily=True)
        currency = plan.currency
        rows += [d for d in plan.daily if start <= d.date <= end]
    rows.sort(key=lambda d: d.date)
    return {
        "currency": currency,
        "today": today.isoformat(),
        "columns": ["date", "balance", "inflow", "outflow"],
        "rows": [[d.date.isoformat(), str(d.balance), str(d.inflow), str(d.outflow)] for d in rows],
    }


def _scope(scope: str) -> Any:
    if scope not in ("all", "mine", "others"):
        raise ToolInputError("scope must be all, mine or others")
    return scope


@tool(
    name="get_installments",
    description=(
        "Purchases paid in installments, what they commit in the next months, the total still to pay by "
        "category, and the loans. `scope` says whose part: all (default), mine or others."
    ),
    parameters={"type": "object", "properties": {"scope": {"type": "string", "enum": ["all", "mine", "others"], "default": "all", "description": "Whose part: all (the whole rows, default), mine (the person's own part after splits with people) or others (what is someone else's)"},}, "additionalProperties": False},
    tags=["read", "forecast"],
)
async def get_installments(*, session: AsyncSession, ctx: CallContext, scope: str = "all") -> dict[str, Any]:
    scope = _scope(scope)
    ws_id = await resolve_workspace_id(session, ctx)
    found = await installment_overview_service.installment_overview(session, ws_id)
    return _out(await recurring_scope_service.scope_installments(session, ws_id, found, scope))


@tool(
    name="get_card_bills",
    description=(
        "Each credit card's bills, and one bill opened: installments, subscriptions and one-off purchases by "
        "category, charged and still expected. Without arguments it opens the first card's open bill. `scope` "
        "says whose part: all (default), mine or others; the bank's own total is the whole bill and is left out "
        "of a scoped read."
    ),
    parameters={
        "type": "object",
        "properties": {
            "account_id": {"type": "string", "format": "uuid", "description": "The card to open"},
            "due_date": {"type": "string", "format": "date", "description": "The bill to open, by due date"},
            "scope": {"type": "string", "enum": ["all", "mine", "others"], "default": "all", "description": "Whose part: all (the whole rows, default), mine (the person's own part after splits with people) or others (what is someone else's)"},
        },
        "additionalProperties": False,
    },
    tags=["read", "forecast", "accounts"],
)
async def get_card_bills(
    *, session: AsyncSession, ctx: CallContext, account_id: str | None = None, due_date: str | None = None,
    scope: str = "all",
) -> dict[str, Any]:
    scope = _scope(scope)
    ws_id = await resolve_workspace_id(session, ctx)
    try:
        rep = await card_bill_report_service.build_card_bills(
            session, ws_id, account_id=parse_uuid(account_id), due_date=parse_date(due_date),
            scope=scope,
        )
    except card_bill_report_service.CardNotFound:
        return {"error": "card not found"}
    return _out(rep)


@tool(
    name="get_card_recurring",
    description=(
        "Subscriptions and habits detected on credit cards over the last 12 months. `scope` says whose part: "
        "all (default), mine (the person's own part of a purchase split with people) or others. A habit the "
        "person counted together with others (ADR 0203) lists them in `merged` and carries every purchase of the "
        "group in its figures; join or separate habits with propose_merge_card_habits. A subscription that changed its name and was counted with the new one (ADR 0205) lists the old name in `merged` too, and carries its charges; join or separate them with propose_merge_card_subscriptions. An item the person marked \"not this\" (ADR 0210) comes with `hidden: true`: it is listed, and the person's screens leave it out of their totals; do not count it as a habit or subscription they have."
    ),
    parameters={"type": "object", "properties": {"scope": {"type": "string", "enum": ["all", "mine", "others"], "default": "all", "description": "Whose part: all (the whole rows, default), mine (the person's own part after splits with people) or others (what is someone else's)"},}, "additionalProperties": False},
    tags=["read", "forecast", "recurring"],
)
async def get_card_recurring(*, session: AsyncSession, ctx: CallContext, scope: str = "all") -> dict[str, Any]:
    scope = _scope(scope)
    ws_id = await resolve_workspace_id(session, ctx)
    found = await card_recurring_service.detect_card_recurring(session, ws_id)
    return _out(await recurring_scope_service.scope_card_recurring(session, ws_id, found, scope))


@tool(
    name="get_budget_suggestions",
    description=(
        "Suggested budget amounts per category: the average of recent months plus the installments due in the "
        "month, the registered recurring transactions and the card subscriptions found by the detection. Each "
        "suggestion says how much of it is installments, recurring and subscriptions, and what stays as average, "
        "and carries its category's `spending_type`. For a tighter budget pass `cut`, the amount to spend less a "
        "month: it comes out of the averages of the cuttable categories first (down to zero), then of the "
        "reducible ones (down to half); fixed, essential variable and untyped categories and the charges already "
        "scheduled are never cut, and categories that already have a budget are left as they are. Each suggestion "
        "then shows its `cut_amount`, and `cut` says what was reached, from which level, what is `short`, and the "
        "flexible categories whose scheduled charges (`commitments`) only cancelling would save."
    ),
    parameters={
        "type": "object",
        "properties": {
            "month": _MONTH,
            "months": {"type": "integer", "minimum": 1, "maximum": 24, "default": 3},
            "cut": {"type": "number", "exclusiveMinimum": 0, "description": "Spend this much less a month, in the workspace's currency"},
        },
        "additionalProperties": False,
    },
    tags=["read", "budgets"],
)
async def get_budget_suggestions(
    *, session: AsyncSession, ctx: CallContext, month: str | None = None, months: int = 3, cut: float | None = None
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    rep = await budget_service.get_budget_suggestions(
        session, ws_id, ctx.user_id, parse_date(month), int(months),
        Decimal(str(cut)).quantize(Decimal("0.01")) if cut else None,
    )
    return _out(rep)


@tool(
    name="get_budget_rollover_summary",
    description="End-of-month surplus or deficit per budgeted category, for carrying the balance to the next month.",
    parameters={
        "type": "object",
        "properties": {"month": _MONTH},
        "required": ["month"],
        "additionalProperties": False,
    },
    tags=["read", "budgets"],
)
async def get_budget_rollover_summary(*, session: AsyncSession, ctx: CallContext, month: str) -> dict[str, Any]:
    target = parse_date(month)
    if target is None:
        raise ToolInputError("month is required")
    ws_id = await resolve_workspace_id(session, ctx)
    return _out(await budget_service.get_budget_rollover_summary(session, ws_id, ctx.user_id, target))


@tool(
    name="get_month_close",
    description=(
        "Closing a month: how it went, what changed in it (price changes of recurring transactions and of the "
        "subscriptions found on the cards, these with a `key` and no recurring_id; installments that ended; savings) "
        "and the proposed budget for the next month (a row per side, `direction` `inflow` or `outflow`, for a "
        "category with separate directions; `auto` for any other). Without `month` it says which month is waiting to be "
        "closed, if any. Read only: it does not close the month."
    ),
    parameters={"type": "object", "properties": {"month": _MONTH}, "additionalProperties": False},
    tags=["read", "budgets"],
)
async def get_month_close(*, session: AsyncSession, ctx: CallContext, month: str | None = None) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    target = parse_date(month)
    if target is None:
        return _out(await month_close_service.pending_month(session, ws_id))
    return _out(await month_close_service.build_month_close(session, ws_id, target.replace(day=1)))


@tool(
    name="get_category_statement",
    description=(
        "Net income and expenses per category group for a month and the months before it, like an income "
        "statement. `month` is YYYY-MM, default the current month. `scope` says whose part is read: `mine` "
        "(default, the person's own part after splits with people and reimbursements), `all` (the whole rows) "
        "or `others` (what is someone else's, as expenses only)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "month": {"type": "string", "pattern": r"^\d{4}-(0[1-9]|1[0-2])$"},
            "months": {"type": "integer", "minimum": 1, "maximum": 12, "default": 3},
            "scope": {"type": "string", "enum": ["mine", "all", "others"], "default": "mine"},
        },
        "additionalProperties": False,
    },
    tags=["read", "reports"],
)
async def get_category_statement(
    *, session: AsyncSession, ctx: CallContext, month: str | None = None, months: int = 3, scope: str = "mine"
) -> dict[str, Any]:
    if scope not in ("mine", "all", "others"):
        raise ToolInputError("scope must be mine, all or others")
    from datetime import date

    from app.core.app_clock import app_today

    try:
        selected = date.fromisoformat(f"{month}-01") if month else app_today().replace(day=1)
    except ValueError:
        raise ToolInputError("month must be YYYY-MM")
    ws_id = await resolve_workspace_id(session, ctx)
    user = await session.get(User, ctx.user_id)
    rep = await category_statement_service.get_category_statement(
        session, ws_id, ctx.user_id, selected, int(months),
        primary_currency=user.primary_currency if user else "USD",
        scope=scope,
    )
    return _out(rep)


@tool(
    name="get_money_map",
    description=(
        "Where the money came from and where it went between two dates, as the Money Map screen shows it: a "
        "node per category with `group` `income`, `expenses`, `contributions` (invested or paid into an asset), "
        "`withdrawals` (taken back from those), `moved_in` and `moved_out` (money lent, a redemption, a "
        "company's expense advanced and paid back, each under its category's name). A row linked to an asset is "
        "a contribution or a withdrawal whatever its category (not so for a transfer category on a savings "
        "account). `result` is income less "
        "expenses; `surplus` is the result plus what came back less what was set aside or lent. Income and "
        "expenses are read as in get_income_consumption: only the person's own part, a card purchase on its "
        "day, each installment in its month, no card bill payments or moves between own accounts; what has no "
        "category (`key` `uncategorized`) is added here. With `scope` `all` there is also a node per person in `advanced` (what was paid for them) and `paid_back` (what they gave back; `key` `reimbursed` with no name is a linked reimbursement), both counted in `result`, while `income` and `expenses` stay the person's own part; the two need not match, what is advanced in one month can come back in another. A negative amount in `expenses` is a category that got back more than it "
        "spent. `round_trips` is money invested and back on the same day, in no node. Only what is done, "
        "unless `forecast` is true: then the month under way is taken to its end, each amount with its `forecast` "
        "part (dated bills, what is left of the budget, the pace of the last months, a card's next installments "
        "and subscriptions), and `forecast.bridge` says line by line why the map's result differs from the month's "
        "result in get_cash_plan. Dates default to the current month up to today. With `group` (and `key`, from a node) it "
        "lists the transactions behind that node instead (and what it still expects, with `forecast`), which add up to it. `group_by` turns the nodes of "
        "`expenses` into spending types (`spending_type`; `untyped` for none) or natures (`nature`: `debt`, "
        "`installment`, `subscription`, `recurring` a registered bill, `habit` a card habit, `one_off` the rest, `budget` what is left of a budget, only forecast; "
        "each expense is in the first that fits), with the `categories` inside each and the same totals; to open "
        "one, send the same `group_by`, and `category` for one category of it."
    ),
    parameters={
        "type": "object",
        "properties": {
            "date_from": {"type": "string", "format": "date"},
            "date_to": {"type": "string", "format": "date", "description": "Not after today."},
            "group": {
                "type": "string",
                "enum": list(get_args(MoneyMapGroup)),
            },
            "key": {"type": "string", "description": "A node's `key`; needs `group`."},
            "group_by": {"type": "string", "enum": ["category", "spending_type", "nature"], "default": "category"},
            "category": {
                "type": "string", "description": "A `key` from the node's `categories`; needs `group`.",
            },
            "forecast": {
                "type": "boolean", "default": False,
                "description": "The month under way to its end; refused for any other dates.",
            },
            "scope": {
                "type": "string", "enum": list(get_args(MoneyMapScope)), "default": "mine",
                "description": "`all` adds the people: what was paid for them and what they paid back.",
            },
        },
        "additionalProperties": False,
    },
    tags=["read", "reports"],
)
async def get_money_map(
    *,
    session: AsyncSession,
    ctx: CallContext,
    date_from: str | None = None,
    date_to: str | None = None,
    group: str | None = None,
    key: str | None = None,
    group_by: str = "category",
    category: str | None = None,
    forecast: bool = False,
    scope: str = "mine",
) -> dict[str, Any]:
    if scope not in get_args(MoneyMapScope):
        raise ToolInputError("scope must be one of " + ", ".join(get_args(MoneyMapScope)))
    if group_by not in get_args(MoneyMapGroupBy):
        raise ToolInputError("group_by must be one of " + ", ".join(get_args(MoneyMapGroupBy)))
    if group is not None and group not in get_args(MoneyMapGroup):
        raise ToolInputError("group must be one of " + ", ".join(get_args(MoneyMapGroup)))
    if (key is not None or category is not None) and group is None:
        raise ToolInputError("key and category need group")
    today = app_today()
    end = min(parse_date(date_to) or today, today)
    start = parse_date(date_from) or end.replace(day=1)
    if start > end:
        raise ToolInputError("date_from must be on or before date_to, and not after today")
    if forecast and not money_map_service.can_forecast(start, end, today, None):
        raise ToolInputError("forecast is only for the current month: leave the dates out")
    ws_id = await resolve_workspace_id(session, ctx)
    by = cast(MoneyMapGroupBy, group_by)
    if group is None:
        return _out(
            await money_map_service.build_money_map(
                session, ws_id, start, end, group_by=by, forecast=forecast, scope=cast(MoneyMapScope, scope)
            )
        )
    return _out(
        await money_map_service.node_transactions(
            session, ws_id, start, end, cast(MoneyMapGroup, group), key, group_by=by, category=category,
            forecast=forecast, scope=cast(MoneyMapScope, scope),
        )
    )


@tool(
    name="get_getting_started",
    description=(
        "The first-steps trail of this workspace: which steps (accounts, transactions, categories, budget, "
        "and so on) are done, read from the workspace's own rows and the person's marks."
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    tags=["read", "onboarding"],
)
async def get_getting_started(*, session: AsyncSession, ctx: CallContext) -> dict[str, Any]:
    from app.models.workspace import Workspace

    ws_id = await resolve_workspace_id(session, ctx)
    workspace = await session.get(Workspace, ws_id)
    if workspace is None:
        raise ToolInputError("workspace not found")
    progress = await getting_started_service.get_progress(
        session, ws_id, onboarding_trail_service.marks_of(workspace)
    )
    return _out(progress.__dict__)


@tool(
    name="get_number_history",
    description=(
        "When and by how much the top figures of a screen moved, newest first (ADR 0198): the figures kept "
        "each time the screen was worked out and they differed from the last ones. Use it to answer when "
        "a total changed and whether a deploy or the data did it. `view` is the screen's read: "
        "get_card_recurring (Habits and Subscriptions: habits_monthly_active, habits_spent_12m, habits_active, "
        "habits_emerging, subscriptions_monthly, subscriptions_annual, subscriptions_active) or "
        "get_installments (remaining_total, purchases, next_month_committed, loans); get_cash_plan "
        "(available_now, month_inflow, month_outflow, lowest_balance, end_of_month); get_budget_report "
        "(planned_outflow, actual_outflow, unbudgeted_outflow, planned_inflow, actual_inflow); "
        "get_income_consumption (income, consumption, net); get_category_statement (income, expenses); "
        "get_money_map (income, expenses, surplus); get_debt_overview (total_debt, total_commitments, grand_total, "
        "monthly_cost, interest_next_12m); get_card_bills (current_bills, next_bills, all cards); "
        "budget_comparison (budgeted, spent). A month's or bill's figures carry `question.period` and are a "
        "series of their own. Each record has "
        "`values` (exact text), `changes` (name, before, after, against the record before it in the same "
        "series inside this answer; null for the oldest of each series) and `code_changed` (true: a deploy "
        "happened between the two records, so the data was not the only possible cause; false: the code was "
        "the same, so the data moved it). `question` says which question (for example the scope) the series "
        "belongs to. Only the totals are kept, never the items, so it says when and how much, not which item. "
        "Empty until the instance turns NUMBER_HISTORY_ENABLED on. Page back with `before`."
    ),
    parameters={
        "type": "object",
        "properties": {
            "view": {"type": "string", "description": "The screen's read, one of those in the tool description"},
            "question_key": {"type": "string", "description": "One question of the screen, from an earlier record"},
            "before": {"type": "string", "format": "date-time", "description": "Only records older than this (the previous answer's next_before)"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
        },
        "required": ["view"],
        "additionalProperties": False,
    },
    tags=["read", "reports"],
)
async def get_number_history(
    *,
    session: AsyncSession,
    ctx: CallContext,
    view: str,
    question_key: str | None = None,
    before: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    from datetime import datetime

    views = number_history_service.screen_names()
    if view not in views:
        raise ToolInputError(f"Unknown screen '{view}'. Known: {sorted(views)}")
    try:
        moment = datetime.fromisoformat(before.replace("Z", "+00:00")) if before else None
    except ValueError:
        raise ToolInputError("`before` must be an ISO date-time, as the previous answer's next_before") from None
    ws_id = await resolve_workspace_id(session, ctx)
    return _out(
        await number_history_service.read_history(
            session, ws_id, views[view], question_key_filter=question_key, before=moment, limit=limit
        )
    )
