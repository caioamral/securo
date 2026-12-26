"""Whose part the Recorrentes screens read: all, mine or others (ADR 0179)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import event

from app.models.group import Group, GroupMember
from app.models.transaction_split import TransactionSplit
from app.services import (
    card_recurring_service,
    installment_overview_service,
    money_map_forecast_service,
    own_share_service,
    recurring_scope_service,
)
from app.services.card_bill_report_service import build_card_bills
from tests.test_card_bills import OPEN_DUE, TODAY, _bill, _card_tx, _workspace


def _split(tx, ws, member, amount):
    return TransactionSplit(
        id=uuid.uuid4(), transaction_id=tx.id, workspace_id=ws.id,
        group_member_id=member.id, share_amount=Decimal(amount),
    )


async def _world(session):
    """A card with Netflix split 50/50 with Shay every month, a magazine in
    installments split 50/50, a lunch that is wholly Shay's and a coffee
    that is wholly mine."""
    user_id, ws, [card] = await _workspace(session)
    group = Group(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="People")
    session.add(group)
    await session.flush()
    me = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, name="Me", is_self=True)
    shay = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, name="Shay")
    session.add_all([me, shay])
    txs = []
    for month in range(7, 12):
        txs.append(_card_tx(user_id, ws, card, "NETFLIX.COM", "40.00", date(2026, month, 5)))
    magazine = [
        _card_tx(user_id, ws, card, "MAGAZINE 1/6", "300.00", date(2026, 10, 19)),
        _card_tx(user_id, ws, card, "MAGAZINE 2/6", "300.00", date(2026, 11, 19)),
    ]
    lunch = _card_tx(user_id, ws, card, "RESTAURANTE SHAY", "80.00", date(2026, 11, 12))
    coffee = _card_tx(user_id, ws, card, "CAFE MEU", "20.00", date(2026, 11, 13))
    session.add_all([*txs, *magazine, lunch, coffee])
    await session.flush()
    for tx in txs:
        session.add_all([_split(tx, ws, me, "20.00"), _split(tx, ws, shay, "20.00")])
    for tx in magazine:
        session.add_all([_split(tx, ws, me, "150.00"), _split(tx, ws, shay, "150.00")])
    session.add(_split(lunch, ws, shay, "80.00"))
    await session.commit()
    return ws, card


@pytest.mark.asyncio
async def test_card_recurring_reads_each_part(session):
    ws, _ = await _world(session)
    found = await card_recurring_service.detect_card_recurring(session, ws.id, reference_date=TODAY)

    async def netflix(scope):
        scoped = await recurring_scope_service.scope_card_recurring(session, ws.id, found, scope)
        return next((i for i in scoped.items if i.brand.startswith("netflix")), None), scoped

    whole, _ = await netflix("all")
    assert whole is not None and whole.monthly_cost == Decimal("40.00")
    mine, scoped = await netflix("mine")
    assert mine is not None and mine.monthly_cost == Decimal("20.00") and mine.annual_cost == whole.annual_cost / 2
    assert scoped.active_subscriptions_monthly == Decimal("20.00")
    others, scoped = await netflix("others")
    assert others is not None and others.monthly_cost == Decimal("20.00")
    # The detection itself was not touched.
    assert found.items[0].monthly_cost in (Decimal("40.00"), whole.monthly_cost)
    assert (await netflix("all"))[0].monthly_cost == Decimal("40.00")


@pytest.mark.asyncio
async def test_installments_read_each_part(session):
    ws, _ = await _world(session)
    found = await installment_overview_service.installment_overview(session, ws.id, reference_date=TODAY)
    magazine = next(p for p in found.purchases if "MAGAZINE" in p.description.upper())
    assert magazine.remaining_amount is not None
    assert magazine.monthly_amount == Decimal("300.00")

    mine = await recurring_scope_service.scope_installments(session, ws.id, found, "mine")
    others = await recurring_scope_service.scope_installments(session, ws.id, found, "others")
    m = next(p for p in mine.purchases if "MAGAZINE" in p.description.upper())
    o = next(p for p in others.purchases if "MAGAZINE" in p.description.upper())
    assert m.monthly_amount == o.monthly_amount == Decimal("150.00")
    assert m.remaining_amount == o.remaining_amount == magazine.remaining_amount / 2
    assert mine.remaining_total + others.remaining_total == found.remaining_total
    assert [c.amount for c in mine.committed_by_month][0] + [c.amount for c in others.committed_by_month][0] == (
        found.committed_by_month[0].amount
    )
    assert others.loans == []
    # The answer kept for the data version is not altered.
    assert next(p for p in found.purchases if "MAGAZINE" in p.description.upper()).monthly_amount == Decimal("300.00")


@pytest.mark.asyncio
async def test_card_bills_read_each_part(session):
    ws, card = await _world(session)
    whole = _bill(await build_card_bills(session, ws.id, reference_date=TODAY))
    mine = _bill(await build_card_bills(session, ws.id, reference_date=TODAY, scope="mine"))
    others = _bill(await build_card_bills(session, ws.id, reference_date=TODAY, scope="others"))
    assert mine.due_date == others.due_date == whole.due_date == OPEN_DUE
    assert mine.projected_total + others.projected_total == whole.projected_total
    assert mine.projected_total < whole.projected_total
    # The wholly-Shay lunch is not on my bill; the wholly-mine coffee is not on the others'.
    assert not any("SHAY" in ln.description.upper() for ln in mine.lines)
    assert not any("CAFE" in ln.description.upper() for ln in others.lines)
    assert any("CAFE" in ln.description.upper() for ln in mine.lines)
    assert mine.bank_total is None and others.bank_total is None


@pytest.mark.asyncio
async def test_scope_costs_a_flat_number_of_queries(session):
    """Another scope adds only the few queries about the rows that are split,
    and none when nothing is: not one per item (ADR 0098)."""
    ws, _ = await _world(session)
    engine = session.bind.sync_engine
    found = await card_recurring_service.detect_card_recurring(session, ws.id, reference_date=TODAY)
    overview = await installment_overview_service.installment_overview(session, ws.id, reference_date=TODAY)

    async def count(call) -> int:
        seen: list[str] = []
        listener = lambda conn, cursor, statement, *args: seen.append(statement)  # noqa: E731
        event.listen(engine, "before_cursor_execute", listener)
        try:
            await call()
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    async def read(scope):
        await recurring_scope_service.scope_card_recurring(session, ws.id, found, scope)
        await recurring_scope_service.scope_installments(session, ws.id, overview, scope)

    assert await count(lambda: read("all")) == 0
    await count(lambda: read("mine"))  # warm what the session keeps
    # Five queries per screen (which rows are split, the rows, their lines,
    # reimbursements, settlements), however many items it has.
    mine = await count(lambda: read("mine"))
    assert mine <= 10
    assert await count(lambda: read("others")) == mine


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["card-recurring", "installments", "card-bills"])
async def test_the_routes_take_a_scope(client, auth_headers, path):
    for scope in ("all", "mine", "others"):
        ok = await client.get(f"/api/forecast/{path}", params={"scope": scope}, headers=auth_headers)
        assert ok.status_code == 200, ok.text
    bad = await client.get(f"/api/forecast/{path}", params={"scope": "nobody"}, headers=auth_headers)
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_the_assistant_reads_the_scope(session, test_user, test_workspace):
    import mcp_server.tools  # noqa: F401
    from mcp_server.auth import CallContext
    from mcp_server.registry import REGISTRY, ToolInputError

    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())
    for name in ("get_card_recurring", "get_installments", "get_card_bills"):
        tool = REGISTRY[name]
        assert tool.parameters["properties"]["scope"]["enum"] == ["all", "mine", "others"]
        assert "scope" in tool.description
        await tool.handler(session=session, ctx=ctx, scope="mine")
        with pytest.raises(ToolInputError):
            await tool.handler(session=session, ctx=ctx, scope="nobody")


async def _uneven_world(session):
    """A habit whose small purchase is almost all Shay's and whose big one is
    all mine (two months of an airline), and a plan split only in its last
    charge."""
    user_id, ws, [card] = await _workspace(session)
    group = Group(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="People")
    session.add(group)
    await session.flush()
    me = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, name="Me", is_self=True)
    shay = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, name="Shay")
    session.add_all([me, shay])
    small = _card_tx(user_id, ws, card, "AIRLINE AAA", "800.00", date(2026, 10, 12))
    big = _card_tx(user_id, ws, card, "AIRLINE BBB", "3200.00", date(2026, 11, 14))
    plan = [_card_tx(user_id, ws, card, "NETFLIX.COM", "40.00", date(2026, month, 5)) for month in range(7, 12)]
    session.add_all([small, big, *plan])
    await session.flush()
    session.add_all([_split(small, ws, me, "20.00"), _split(small, ws, shay, "780.00")])
    session.add(_split(plan[-1], ws, shay, "40.00"))
    await session.commit()
    return ws


@pytest.mark.asyncio
async def test_a_habit_split_unevenly_is_read_purchase_by_purchase(session):
    ws = await _uneven_world(session)
    found = await card_recurring_service.detect_card_recurring(session, ws.id, reference_date=TODAY)

    async def airline(scope):
        scoped = await recurring_scope_service.scope_card_recurring(session, ws.id, found, scope)
        return next(i for i in scoped.items if i.brand == "airline")

    whole, mine, others = await airline("all"), await airline("mine"), await airline("others")
    # Shay's is what Shay has in the purchases, not the average of 97.5% and 0%.
    assert others.annual_cost == Decimal("780.00")
    assert mine.annual_cost == Decimal("3220.00")
    assert mine.monthly_cost + others.monthly_cost == pytest.approx(whole.monthly_cost, abs=Decimal("0.01"))
    months = {m.month: (m.total, m.count) for m in others.monthly_series}
    assert months["2026-10"] == (Decimal("780.00"), 1)
    assert months["2026-11"] == (Decimal("0.00"), 0)
    assert {m.month: m.total for m in mine.monthly_series}["2026-11"] == Decimal("3200.00")
    assert [c.amount for c in others.category_totals] == [Decimal("780.00")]
    # The last purchase Shay has a part in, and mine.
    assert others.last_amount == Decimal("780.00") and mine.last_amount == Decimal("3200.00")
    # The detection kept for the data version is not altered.
    assert (await airline("all")) == whole and "purchases" not in whole.model_dump()


@pytest.mark.asyncio
async def test_a_plan_split_only_lately_weighs_each_charge_by_value(session):
    ws = await _uneven_world(session)
    found = await card_recurring_service.detect_card_recurring(session, ws.id, reference_date=TODAY)
    others = await recurring_scope_service.scope_card_recurring(session, ws.id, found, "others")
    netflix = next(i for i in others.items if i.brand.startswith("netflix"))
    assert netflix.monthly_cost == Decimal("8.00")  # one charge of five was Shay's
    bills = await build_card_bills(session, ws.id, reference_date=TODAY, scope="others")
    expected = []
    for summary in bills.cards[0].bills:
        one = await build_card_bills(session, ws.id, reference_date=TODAY, due_date=summary.due_date, scope="others")
        assert one.bill
        expected += [ln for ln in one.bill.lines if ln.status == "upcoming"]
    assert expected and {ln.amount for ln in expected if ln.description.startswith("NETFLIX")} == {Decimal("8.00")}


def test_weighted_fraction_is_by_value_and_counts_the_same_without_amounts():
    small, big = uuid.uuid4(), uuid.uuid4()
    fractions = {small: Decimal("0")}
    assert own_share_service.weighted_fraction([small, big], fractions, [Decimal("100"), Decimal("300")]) == Decimal("0.75")
    assert own_share_service.weighted_fraction([small, big], fractions) == Decimal("0.5")
    assert own_share_service.weighted_fraction([small, big], {}, [Decimal("1"), Decimal("1")]) == Decimal("1")


def test_whose_the_others_part_of_a_subscription_is_weighs_each_charge():
    small, big = uuid.uuid4(), uuid.uuid4()
    ana, bia = uuid.uuid4(), uuid.uuid4()
    others = {
        small: [own_share_service.OthersShare(ana, Decimal("1"), False)],
        big: [own_share_service.OthersShare(bia, Decimal("1"), False)],
    }
    shares = money_map_forecast_service._shares_by_value(
        [small, big], {small: Decimal("0"), big: Decimal("0")}, others, [Decimal("100"), Decimal("300")]
    )
    assert {s.person: s.weight for s in shares} == {ana: Decimal("0.25"), bia: Decimal("0.75")}
