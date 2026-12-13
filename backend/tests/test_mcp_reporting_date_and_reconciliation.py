"""Two MCP gaps closed: the competence date of a transaction on
`propose_update_transaction`, and the reconciliation rules (how a synced
charge is matched to a recurring bill) read and changed by proposal."""
import uuid
from datetime import date
from decimal import Decimal

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.reconciliation import ReconciliationRule
from app.models.transaction import Transaction
from app.services import reconciliation_rule_service as rules
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

RECURRING = "reconciliation.match_recurring"


@pytest_asyncio.fixture
async def ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


def _call(name: str):
    return REGISTRY[name].handler


async def _salary(session, test_user, test_workspace, test_account) -> Transaction:
    tx = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        account_id=test_account.id, description="Pix recebido EMPRESA", amount=Decimal("35424.47"),
        amount_primary=Decimal("35424.47"), currency="BRL", date=date(2026, 9, 3),
        effective_date=date(2026, 9, 3), type="credit", source="sync", status="posted",
    )
    session.add(tx)
    await session.commit()
    return tx


async def _fresh_tx(session, pk) -> Transaction:
    session.expire_all()
    return (await session.execute(select(Transaction).where(Transaction.id == pk))).scalar_one()


async def test_reporting_date_preview_then_apply(
    session: AsyncSession, ctx, ext_ctx, test_user, test_workspace, test_account
):
    tx = await _salary(session, test_user, test_workspace, test_account)
    preview = await _call("propose_update_transaction")(
        session=session, ctx=ctx, transaction_id=str(tx.id), reporting_date="2026-08-31"
    )
    assert preview["changes"] == {"reporting_date_override": "2026-08-31"}
    assert preview["target"]["reporting_date"] is None
    assert (await _fresh_tx(session, tx.id)).reporting_date_override is None

    applied = await _call("propose_update_transaction")(
        session=session, ctx=ext_ctx, transaction_id=str(tx.id), reporting_date="2026-08-31", apply=True
    )
    assert applied["applied"] is True
    assert applied["transaction"]["reporting_date"] == "2026-08-31"
    fresh = await _fresh_tx(session, tx.id)
    assert fresh.reporting_date_override == date(2026, 8, 31)
    assert fresh.date == date(2026, 9, 3)  # the bank date stays

    cleared = await _call("propose_update_transaction")(
        session=session, ctx=ext_ctx, transaction_id=str(tx.id), reporting_date="", apply=True
    )
    assert cleared["applied"] is True
    assert (await _fresh_tx(session, tx.id)).reporting_date_override is None


async def test_reporting_date_rejects_bad_input(
    session: AsyncSession, ctx, test_user, test_workspace, test_account
):
    tx = await _salary(session, test_user, test_workspace, test_account)
    bad = await _call("propose_update_transaction")(
        session=session, ctx=ctx, transaction_id=str(tx.id), reporting_date="31/08/2026"
    )
    assert bad["error"] == "invalid reporting_date"
    nothing = await _call("propose_update_transaction")(
        session=session, ctx=ctx, transaction_id=str(tx.id), reporting_date=""
    )
    assert "no reporting date" in nothing["error"]


async def test_list_shows_the_recurring_rule(session: AsyncSession, ctx, test_workspace):
    result = await _call("list_reconciliation_rules")(session=session, ctx=ctx)
    nodes = {n["node"]: n for n in result["nodes"]}
    assert RECURRING in nodes
    [rule] = [r for r in nodes[RECURRING]["rules"] if r["id"] == "same_account_exact"]
    assert rule["when"]["amount"]["match"] == "exact"
    assert rule["outcome"] == "link"


async def test_tolerance_on_a_linking_rule_requires_a_single_candidate(
    session: AsyncSession, ctx, ext_ctx, test_workspace
):
    preview = await _call("propose_update_reconciliation_rule")(
        session=session, ctx=ctx, node=RECURRING, rule_id="same_account_exact",
        amount_tolerance_percent=5,
    )
    assert preview["proposed"]["when"]["amount"] == {"match": "tolerance", "percent": "5"}
    assert preview["proposed"]["when"]["unique_candidate"] is True
    assert preview["notes"]
    stored = (await session.execute(select(ReconciliationRule))).scalars().all()
    assert stored == []  # a preview writes nothing

    applied = await _call("propose_update_reconciliation_rule")(
        session=session, ctx=ext_ctx, node=RECURRING, rule_id="same_account_exact",
        amount_tolerance_percent=5, apply=True,
    )
    assert applied["applied"] is True
    live = await rules.resolve(session, test_workspace.id, RECURRING)
    [rule] = [s for s in live["strategies"] if s["id"] == "same_account_exact"]
    assert rule["when"]["amount"]["match"] == "tolerance"
    assert rule["when"]["amount"]["percent"] == "5"
    assert rule["when"]["unique_candidate"] is True
    # The rest of the shipped rule is kept: only what changed is stored.
    assert rule["when"]["date"] == {"before_days": 3, "after_days": 5}


async def test_window_keeps_the_side_not_given_and_exact_restores(
    session: AsyncSession, ext_ctx, test_workspace
):
    await _call("propose_update_reconciliation_rule")(
        session=session, ctx=ext_ctx, node=RECURRING, rule_id="same_account_exact",
        after_days=7, description_similarity=0.3, apply=True,
    )
    live = await rules.resolve(session, test_workspace.id, RECURRING)
    [rule] = [s for s in live["strategies"] if s["id"] == "same_account_exact"]
    assert rule["when"]["date"] == {"before_days": 3, "after_days": 7}
    assert rule["when"]["description_similarity"] == {"min": "0.3"}


async def test_unsafe_link_is_refused(session: AsyncSession, ext_ctx, test_workspace):
    result = await _call("propose_update_reconciliation_rule")(
        session=session, ctx=ext_ctx, node=RECURRING, rule_id="same_account_exact",
        amount_tolerance_percent=5, unique_candidate=False, apply=True,
    )
    assert result.get("applied") is not True
    assert result["error"]
    live = await rules.resolve(session, test_workspace.id, RECURRING)
    [rule] = [s for s in live["strategies"] if s["id"] == "same_account_exact"]
    assert rule["when"]["amount"]["match"] == "exact"


async def test_unknown_node_and_rule(session: AsyncSession, ctx, test_workspace):
    assert (await _call("propose_update_reconciliation_rule")(
        session=session, ctx=ctx, node="reconciliation.nope", rule_id="x", enabled=False,
    ))["error"] == "unknown node"
    assert (await _call("propose_update_reconciliation_rule")(
        session=session, ctx=ctx, node=RECURRING, rule_id="nope", enabled=False,
    ))["error"] == "rule not found"
