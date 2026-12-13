"""Read tools for the portfolio's Analysis tab (ADR 0133, ADR 0134): what it is
made of, how it did month by month against the CDI, and what the assets being
paid off ask for against the liquid reserve. Each calls the service its
route calls, so the assistant sees what the screen shows."""
from __future__ import annotations

from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.workspace import Workspace
from app.services import allocation_target_service, investment_commitment_service, portfolio_analysis_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id


@tool(
    name="get_portfolio_allocation",
    description=(
        "The Assets > Analysis tab: what the holdings are worth today by asset class (rf_pos, rf_pre, "
        "rf_inflation, stocks_br, reits_br, stocks_intl, funds, pension, crypto, other) and by liquidity "
        "(liquid, until_maturity, illiquid), with each share in percent. `portfolio` is the financial "
        "holdings only; `wealth` adds property, vehicles, things being paid off (in_payment) and the money in "
        "the accounts (`cash`). Values are in `currency`; `unpriced` lists holdings left out for want of an "
        "exchange rate and `unclassified_count` the holdings read as `other` (classify them with "
        "propose_classify_assets). `plan` is the person's target allocation (ADR 0135), when set: each "
        "class's share today against its target, the deviation in percentage points and in money "
        "(positive is above the target) and `out_of_plan` past the tolerance; set it with "
        "propose_set_allocation_targets. Facts, not advice: do not recommend products."
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    tags=["read", "assets"],
)
async def get_portfolio_allocation(*, session: AsyncSession, ctx: CallContext) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    user = await session.get(User, ctx.user_id)
    workspace = await session.get(Workspace, ws_id)
    currency = (user.primary_currency if user else None) or (workspace.default_currency if workspace else "BRL")
    result = await portfolio_analysis_service.build_allocation(session, ws_id, currency)
    payload = jsonable_encoder(result)
    targets = await allocation_target_service.get_targets(session, ws_id)
    plan = allocation_target_service.deviation(result, targets)
    payload["plan"] = jsonable_encoder(
        {
            "tolerance_pp": plan.tolerance_pp,
            "rows": plan.rows,
            "out_of_plan_count": plan.out_of_plan_count,
        }
    ) if targets else None
    return payload


@tool(
    name="get_portfolio_monthly_returns",
    description=(
        "The Assets > Analysis tab: the portfolio's time-weighted return in each of the last 12 or 24 "
        "calendar months (the current one up to today, `partial`), next to the CDI's and the difference in "
        "percentage points, over the financial holdings only (no property, vehicle or thing being paid "
        "off), so money put in or taken out is not counted as gain. Also the return over the range, the "
        "CDI's over the same months, the portfolio as a share of the CDI (`pct_of_cdi`, 110 is 110% do CDI) "
        "and how many months beat it. Percentages, not money. `cdi_available` false means the index could "
        "not be read; say so rather than compare."
    ),
    parameters={
        "type": "object",
        "properties": {"months": {"type": "integer", "enum": list(portfolio_analysis_service.MONTH_RANGES), "default": 12}},
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def get_portfolio_monthly_returns(
    *, session: AsyncSession, ctx: CallContext, months: int = 12
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if int(months) not in portfolio_analysis_service.MONTH_RANGES:
        return {"error": "months must be 12 or 24"}
    workspace = await session.get(Workspace, ws_id)
    currency = workspace.default_currency if workspace else "BRL"
    result = await portfolio_analysis_service.build_monthly_returns(
        session, ws_id, ctx.user_id, currency, int(months)
    )
    return jsonable_encoder(result)


@tool(
    name="get_investment_commitments",
    description=(
        "The Assets > Analysis tab, Commitments: what the recurring bills linked to assets (property "
        "bought off-plan, consortium quotas, funds paid in installments) will pay, month by month over the "
        "next 12, 24, 36 or 60 months from this one, in `currency`, with the running total, against the "
        "liquid reserve today (`reserve`: money in the liquid accounts plus holdings that can be sold any "
        "day). `exceeds_reserve_month` is the first month the running total passes the reserve with NO "
        "income counted (the cash plan, get_cash_plan, is the read with income); null when the reserve "
        "covers the range. Per asset: next payment, what falls in the range, what is left to its end "
        "(`remaining`, null with a bill that has no end date, `open_ended`), and `uncovered` (the contract's "
        "total less what was paid and what the bills still pay, for a part no bill schedules yet). Loan "
        "installments are not here (get_debt_overview). Only months with a payment are listed. Facts, not "
        "advice."
    ),
    parameters={
        "type": "object",
        "properties": {
            "months": {"type": "integer", "enum": list(investment_commitment_service.MONTH_RANGES), "default": 36}
        },
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def get_investment_commitments(
    *, session: AsyncSession, ctx: CallContext, months: int = 36
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if int(months) not in investment_commitment_service.MONTH_RANGES:
        return {"error": "months must be 12, 24, 36 or 60"}
    user = await session.get(User, ctx.user_id)
    workspace = await session.get(Workspace, ws_id)
    currency = (user.primary_currency if user else None) or (workspace.default_currency if workspace else "BRL")
    result = jsonable_encoder(
        await investment_commitment_service.build_commitments(session, ws_id, currency, int(months))
    )
    result["items"] = [item for item in result["items"] if float(item["amount"]) != 0]
    return result
