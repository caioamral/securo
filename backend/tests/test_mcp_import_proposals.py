"""MCP proposal that imports a statement file (ADR 0136)."""
import uuid
from decimal import Decimal

import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.import_log import ImportLog
from app.models.transaction import Transaction
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES

CSV = (
    "Data,Descricao,Valor\n"
    "2026-09-02,Mercado Teste,-120.50\n"
    "2026-09-05,Salario Teste,3000.00\n"
    "2026-09-09,Padaria Teste,-18.90\n"
)
OFX = """OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL
<BANKACCTFROM><BANKID>1<ACCTID>1<ACCTTYPE>CHECKING</BANKACCTFROM>
<BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260910<TRNAMT>-45.00<FITID>A1<MEMO>Farmacia Teste</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260911<TRNAMT>-12.00<FITID>A2<MEMO>Cafe Teste</STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
"""


def _h():
    return REGISTRY["propose_import_transactions"].handler


@pytest_asyncio.fixture
async def ctx(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id)


@pytest_asyncio.fixture
async def ext(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)


@pytest_asyncio.fixture
async def acct(session: AsyncSession, test_user, test_workspace) -> Account:
    a = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Conta", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(a)
    await session.commit()
    session.expunge(a)
    return a


async def _count(session: AsyncSession, account_id: uuid.UUID) -> int:
    return (
        await session.execute(
            select(func.count()).select_from(Transaction).where(Transaction.account_id == account_id)
        )
    ).scalar_one()


async def test_registered_as_proposal_in_import_module():
    assert REGISTRY["propose_import_transactions"].is_proposal
    assert TOOL_MODULES["propose_import_transactions"] == ModuleId.IMPORT


async def test_preview_writes_nothing_and_counts(session, ctx, acct):
    out = await _h()(session=session, ctx=ctx, account_id=str(acct.id), filename="s.csv", content=CSV)
    assert out["kind"] == "import_transactions"
    assert out["detected_format"] == "csv"
    assert out["parsed_count"] == 3
    assert out["would_import"] == 3
    assert out["would_skip_duplicates"] == 0
    assert out["period"] == {"from": "2026-09-02", "to": "2026-09-09"}
    assert "applied" not in out
    assert await _count(session, acct.id) == 0
    logs = (await session.execute(select(func.count()).select_from(ImportLog))).scalar_one()
    assert logs == 0


async def test_apply_needs_external_client(session, ctx, acct):
    out = await _h()(session=session, ctx=ctx, account_id=str(acct.id), filename="s.csv", content=CSV, apply=True)
    assert "applied" not in out
    assert await _count(session, acct.id) == 0


async def test_apply_imports_then_second_run_skips_duplicates(session, ext, acct):
    first = await _h()(session=session, ctx=ext, account_id=str(acct.id), filename="s.csv", content=CSV, apply=True)
    assert first["applied"] is True
    assert first["imported"] == 3
    assert first["import_log_id"]
    assert await _count(session, acct.id) == 3

    again = await _h()(session=session, ctx=ext, account_id=str(acct.id), filename="s.csv", content=CSV)
    assert again["would_import"] == 0
    assert again["would_skip_duplicates"] == 3
    assert await _count(session, acct.id) == 3


async def test_ofx_via_base64(session, ext, acct):
    import base64

    out = await _h()(
        session=session, ctx=ext, account_id=str(acct.id), filename="x.ofx",
        content_base64=base64.b64encode(OFX.encode()).decode(), apply=True,
    )
    assert out["detected_format"] == "ofx"
    assert out["imported"] == 2


async def test_csv_needing_mapping(session, ctx, acct):
    odd = "colA,colB,colC\n2026-09-02,Coisa,10\n"
    out = await _h()(session=session, ctx=ctx, account_id=str(acct.id), filename="o.csv", content=odd)
    assert out["needs_column_mapping"] is True
    assert out["csv_columns"] == ["colA", "colB", "colC"]
    mapped = await _h()(
        session=session, ctx=ctx, account_id=str(acct.id), filename="o.csv", content=odd,
        column_mapping={"date": "colA", "description": "colB", "amount": "colC"},
    )
    assert mapped["would_import"] == 1


async def test_errors(session, ctx, acct):
    h = _h()
    assert (await h(session=session, ctx=ctx, account_id="nope", filename="a.csv", content=CSV))["error"]
    assert (await h(session=session, ctx=ctx, account_id=str(uuid.uuid4()), filename="a.csv", content=CSV))["error"] == "account not found"
    assert "required" in (await h(session=session, ctx=ctx, account_id=str(acct.id), filename="a.csv"))["error"]
    assert "either" in (await h(session=session, ctx=ctx, account_id=str(acct.id), filename="a.csv", content="x", content_base64="eA=="))["error"]
    pdf = await h(session=session, ctx=ctx, account_id=str(acct.id), filename="a.pdf", content="%PDF-1.4 x")
    assert "PDF" in pdf["error"]


async def test_other_workspace_account_refused(session, ctx, test_user, acct):
    from app.models.workspace import Workspace

    other = Workspace(id=uuid.uuid4(), name="Outro", created_by_user_id=test_user.id)
    session.add(other)
    await session.flush()
    foreign = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=other.id,
        name="X", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(foreign)
    await session.commit()
    out = await _h()(session=session, ctx=ctx, account_id=str(foreign.id), filename="a.csv", content=CSV)
    assert out["error"] == "account not found"
