"""Read tools for the portfolio's Analysis tab (ADR 0133): what it is made of
and how it did month by month against the CDI. Each calls the service its
route calls, so the assistant sees what the screen shows."""
from __future__ import annotations

from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.workspace import Workspace
from app.services import portfolio_analysis_service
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
        "propose_classify_assets). Facts, not advice: do not recommend products."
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
    return jsonable_encoder(result)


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
