"""MCP proposal that imports the B3 movement statement (ADR 0167)."""
import base64
from decimal import Decimal
from typing import Optional

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.asset import Asset
from app.models.asset_transaction import AssetTransaction
from app.models.import_log import ImportLog
from app.providers.market_price import MarketPriceProvider, MarketSymbolQuote, set_market_price_provider
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES
from tests.test_b3_statement import _row, _xlsx

pytestmark = pytest.mark.asyncio


class _Provider(MarketPriceProvider):
    name = "stub"

    async def search(self, query: str, limit: int = 20):
        return []

    async def get_quote(self, symbol: str) -> Optional[MarketSymbolQuote]:
        return MarketSymbolQuote(
            symbol=symbol, name=symbol, exchange="BVMF", currency="BRL", price=40.0, quote_type="EQUITY",
        )

    async def get_latest_prices(self, symbols):
        return {s.upper(): Decimal("40") for s in symbols}


@pytest_asyncio.fixture(autouse=True)
async def _provider():
    set_market_price_provider(_Provider())
    yield
    set_market_price_provider(None)


def _h():
    return REGISTRY["propose_import_b3_statement"].handler


@pytest_asyncio.fixture
async def ctx(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id)


@pytest_asyncio.fixture
async def ext(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)


def _file(*rows) -> str:
    return base64.b64encode(_xlsx(*rows)).decode()


FILE = _file(
    _row("Credito", "01/06/2024", "Transferência - Liquidação", "PETR4 - PETROBRAS", 40, 38),
    _row("Credito", "02/06/2024", "Transferência - Liquidação", "VALE3 - VALE S.A.", 10, 70),
    _row("Debito", "03/07/2024", "Transferência - Liquidação", "VALE3 - VALE S.A.", 10, 72),
    _row("Debito", "04/07/2025", "Direitos de Subscrição - Exercido", "OIBR1 - OI S.A", 2),
)


async def _ledger(session: AsyncSession) -> int:
    return (await session.execute(select(func.count()).select_from(AssetTransaction))).scalar_one()


async def test_registered_as_proposal_in_the_assets_module():
    assert REGISTRY["propose_import_b3_statement"].is_proposal
    assert TOOL_MODULES["propose_import_b3_statement"] == ModuleId.ASSETS


async def test_preview_counts_what_would_land_and_writes_nothing(session, ctx):
    out = await _h()(session=session, ctx=ctx, filename="movimentacao.xlsx", content_base64=FILE)
    assert out["kind"] == "import_b3_statement"
    assert (out["parsed_count"], out["would_import"]) == (3, 3)
    assert [u["reason"] for u in out["unsupported"]] == ["unsupported_movement"]
    assert "applied" not in out
    assert await _ledger(session) == 0
    assert (await session.execute(select(func.count()).select_from(ImportLog))).scalar_one() == 0


async def test_only_held_leaves_out_what_was_sold_in_full(session, ctx):
    out = await _h()(session=session, ctx=ctx, filename="m.xlsx", content_base64=FILE, only_held=True)
    assert out["parsed_count"] == 1
    assert [o["ticker"] for o in out["sample"]] == ["PETR4.SA"]


async def test_apply_needs_an_external_client(session, ctx):
    out = await _h()(session=session, ctx=ctx, filename="m.xlsx", content_base64=FILE, apply=True)
    assert "applied" not in out
    assert await _ledger(session) == 0


async def test_apply_writes_the_orders_and_a_log(session, ext):
    out = await _h()(session=session, ctx=ext, filename="m.xlsx", content_base64=FILE, apply=True)
    assert out["applied"] is True and out["imported"] == 3 and out["import_log_id"]
    assert await _ledger(session) == 3
    petr = (await session.execute(select(Asset).where(Asset.ticker == "PETR4.SA"))).scalar_one()
    assert petr.units == Decimal("40")


async def test_a_file_that_is_not_a_spreadsheet_is_refused(session, ctx):
    bad = base64.b64encode(b"ticker,date\n").decode()
    out = await _h()(session=session, ctx=ctx, filename="m.csv", content_base64=bad)
    assert "not an .xlsx" in out["error"]
