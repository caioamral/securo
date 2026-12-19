"""The assistant adds people, splits a part of an expense and records a part of a Pix (ADR 0181)."""
import uuid
from decimal import Decimal

from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.agents.api.proposals import APPLIED_BY_THE_TOOL
from app.models.group import Group, GroupMember
from app.models.group_settlement import GroupSettlement
from app.models.transaction_split import TransactionSplit
from app.services.own_share_service import my_share_fractions
from app.services.rule_people_service import PEOPLE_GROUP_NOTE
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.test_rule_people_actions import _tx, _world

TOOLS = ("propose_add_person", "propose_split_with_person", "propose_receive_from_person")


def _ctx(test_user, test_workspace):
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)


async def _splits(session, tx_id):
    rows = (await session.execute(select(TransactionSplit).where(TransactionSplit.transaction_id == tx_id))).scalars()
    return {r.group_member_id: r.share_amount for r in rows}


def test_the_tools_are_proposals_and_their_cards_run_the_tool():
    for name in TOOLS:
        assert REGISTRY[name].is_proposal
        assert name in APPLIED_BY_THE_TOOL


async def test_a_person_is_added_and_the_group_made_the_first_time(session, test_user, test_workspace):
    ctx = _ctx(test_user, test_workspace)
    propose = REGISTRY["propose_add_person"].handler

    preview = await propose(session=session, ctx=ctx, name="Shay", pays_on_day=5)
    assert preview["kind"] == "add_person" and preview["creates_group"] is True
    assert (await session.execute(select(func.count()).select_from(Group))).scalar_one() == 0

    done = await propose(session=session, ctx=ctx, name="Shay", pays_on_day=5, apply=True)
    assert done["applied"] is True
    group = (await session.execute(select(Group).where(Group.notes == PEOPLE_GROUP_NOTE))).scalar_one()
    members = {m.name: m for m in (await session.execute(select(GroupMember).where(GroupMember.group_id == group.id))).scalars()}
    assert members["Me"].is_self and members["Shay"].pays_on_day == 5

    again = await propose(session=session, ctx=ctx, name="avaaz", apply=True)
    assert again["applied"] is True and again["creates_group"] is False
    clash = await propose(session=session, ctx=ctx, name="Shay", apply=True)
    assert "already" in clash["error"]
    assert "pays_on_day" in (await propose(session=session, ctx=ctx, name="X", charges_until_day=3))["error"]


async def test_a_part_of_an_expense_goes_to_the_person_and_only_with_apply(session, test_user, test_workspace):
    account, _, me, shay = await _world(session, test_user, test_workspace)
    trip = _tx(test_user, test_workspace, account, "HEARTH", amount="1104.24")
    tip = _tx(test_user, test_workspace, account, "RAMEN", amount="100.00", day=11)
    whole = _tx(test_user, test_workspace, account, "UBER", amount="50.00", day=12)
    session.add_all([trip, tip, whole])
    await session.commit()
    ctx = _ctx(test_user, test_workspace)
    propose = REGISTRY["propose_split_with_person"].handler
    items = [
        {"transaction_id": str(trip.id), "percent": 79.46},
        {"transaction_id": str(tip.id), "amount": 80},
        {"transaction_id": str(whole.id)},
    ]

    preview = await propose(session=session, ctx=ctx, person="Shay", items=items)
    assert preview["kind"] == "split_with_person" and preview["count"] == 3 and "applied" not in preview
    by_id = {line["transaction_id"]: line for line in preview["transactions"]}
    assert by_id[str(trip.id)]["person_part"] == "877.43" and by_id[str(trip.id)]["your_part"] == "226.81"
    assert by_id[str(tip.id)]["your_part"] == "20.00"
    assert await _splits(session, trip.id) == {}

    done = await propose(session=session, ctx=ctx, person="Shay", items=items, apply=True)
    assert done["applied"] is True
    assert await _splits(session, tip.id) == {shay.id: Decimal("80.00"), me.id: Decimal("20.00")}
    assert await _splits(session, whole.id) == {shay.id: Decimal("50.00")}
    fractions = await my_share_fractions(session, [trip, tip, whole], test_workspace.id)
    assert fractions[tip.id] == Decimal("0.2") and fractions[whole.id] == Decimal("0")
    assert fractions[trip.id] == Decimal("0.2054") or round(fractions[trip.id], 2) == Decimal("0.21")


async def test_a_split_is_all_or_nothing_and_never_overwrites(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    fine = _tx(test_user, test_workspace, account, "FINE", amount="100.00")
    taken = _tx(test_user, test_workspace, account, "TAKEN", amount="100.00", day=11)
    credit = _tx(test_user, test_workspace, account, "PIX", kind="credit", amount="100.00", day=12)
    session.add_all([fine, taken, credit])
    await session.commit()
    ctx = _ctx(test_user, test_workspace)
    propose = REGISTRY["propose_split_with_person"].handler
    first = await propose(
        session=session, ctx=ctx, person="shay", items=[{"transaction_id": str(taken.id), "percent": 50}], apply=True
    )
    assert first["applied"] is True

    result = await propose(
        session=session,
        ctx=ctx,
        person="Shay",
        items=[
            {"transaction_id": str(fine.id), "percent": 50},
            {"transaction_id": str(taken.id), "percent": 10},
            {"transaction_id": str(credit.id)},
            {"transaction_id": str(uuid.uuid4())},
            {"transaction_id": str(fine.id)},
        ],
        apply=True,
    )
    assert "applied" not in result
    assert await _splits(session, fine.id) == {}

    too_much = await propose(
        session=session, ctx=ctx, person="Shay", items=[{"transaction_id": str(fine.id), "amount": 150}], apply=True
    )
    assert too_much["problems"][0]["problem"].startswith("the person's part must be")
    both = await propose(
        session=session,
        ctx=ctx,
        person="Shay",
        items=[{"transaction_id": str(fine.id), "amount": 10, "percent": 10}],
        apply=True,
    )
    assert "not both" in both["problems"][0]["problem"]
    nobody = await propose(session=session, ctx=ctx, person="Ghost", items=[{"transaction_id": str(fine.id)}])
    assert "person not found" in nobody["error"]


async def test_only_a_part_of_a_pix_is_a_payback(session, test_user, test_workspace):
    account, group, me, shay = await _world(session, test_user, test_workspace)
    mixed = _tx(test_user, test_workspace, account, "PIX MISTO", kind="credit", amount="38292.31")
    whole = _tx(test_user, test_workspace, account, "PIX INTEIRO", kind="credit", amount="877.46", day=11)
    expense = _tx(test_user, test_workspace, account, "GASTO", amount="10.00", day=12)
    session.add_all([mixed, whole, expense])
    await session.commit()
    ctx = _ctx(test_user, test_workspace)
    propose = REGISTRY["propose_receive_from_person"].handler
    items = [{"transaction_id": str(mixed.id), "amount": 6933.27}, {"transaction_id": str(whole.id)}]

    preview = await propose(session=session, ctx=ctx, person="Shay", items=items)
    lines = {line["transaction_id"]: line for line in preview["transactions"]}
    assert lines[str(mixed.id)]["payback"] == "6933.27" and lines[str(mixed.id)]["stays_income"] == "31359.04"
    assert lines[str(whole.id)]["stays_income"] == "0.00"
    assert (await session.execute(select(func.count()).select_from(GroupSettlement))).scalar_one() == 0

    done = await propose(session=session, ctx=ctx, person="Shay", items=items, apply=True)
    assert done["applied"] is True
    paid = {
        s.receiver_transaction_id: s.amount
        for s in (await session.execute(select(GroupSettlement))).scalars()
    }
    assert paid == {mixed.id: Decimal("6933.27"), whole.id: Decimal("877.46")}

    again = await propose(session=session, ctx=ctx, person="Shay", items=items[:1], apply=True)
    assert "already has" in again["problems"][0]["problem"]
    debit = await propose(session=session, ctx=ctx, person="Shay", items=[{"transaction_id": str(expense.id)}])
    assert "only a credit" in debit["problems"][0]["problem"]
    over = await propose(
        session=session, ctx=ctx, person="Shay", items=[{"transaction_id": str(expense.id), "amount": 5}]
    )
    assert over["problems"]


async def test_no_group_means_a_clear_message(session, test_user, test_workspace):
    ctx = _ctx(test_user, test_workspace)
    for name in ("propose_split_with_person", "propose_receive_from_person"):
        out = await REGISTRY[name].handler(session=session, ctx=ctx, person="Shay", items=[{"transaction_id": str(uuid.uuid4())}])
        assert "propose_add_person" in out["error"]


async def test_replace_swaps_a_split_among_people_but_never_a_payback(session, test_user, test_workspace):
    account, _, me, shay = await _world(session, test_user, test_workspace)
    trip = _tx(test_user, test_workspace, account, "UBER", amount="100.00")
    plain = _tx(test_user, test_workspace, account, "PLAIN", amount="40.00", day=11)
    session.add_all([trip, plain])
    await session.commit()
    ctx = _ctx(test_user, test_workspace)
    propose = REGISTRY["propose_split_with_person"].handler
    await propose(
        session=session, ctx=ctx, person="Shay", items=[{"transaction_id": str(trip.id), "percent": 79.46}], apply=True
    )
    assert await _splits(session, trip.id) == {shay.id: Decimal("79.46"), me.id: Decimal("20.54")}

    without = await propose(session=session, ctx=ctx, person="Shay", items=[{"transaction_id": str(trip.id)}])
    assert "clear that first" in without["problems"][0]["problem"]

    items = [{"transaction_id": str(trip.id)}, {"transaction_id": str(plain.id), "percent": 50}]
    preview = await propose(session=session, ctx=ctx, person="Shay", items=items, replace=True)
    by_id = {line["transaction_id"]: line for line in preview["transactions"]}
    assert by_id[str(trip.id)]["replaces_split"] is True and "replaces_split" not in by_id[str(plain.id)]
    assert await _splits(session, trip.id) == {shay.id: Decimal("79.46"), me.id: Decimal("20.54")}

    done = await propose(session=session, ctx=ctx, person="Shay", items=items, replace=True, apply=True)
    assert done["applied"] is True
    assert await _splits(session, trip.id) == {shay.id: Decimal("100.00")}
    assert await _splits(session, plain.id) == {shay.id: Decimal("20.00"), me.id: Decimal("20.00")}

    pix = _tx(test_user, test_workspace, account, "PIX", kind="credit", amount="100.00", day=12)
    session.add(pix)
    await session.commit()
    await REGISTRY["propose_receive_from_person"].handler(
        session=session, ctx=ctx, person="Shay", items=[{"transaction_id": str(pix.id)}], apply=True
    )
    again = await propose(session=session, ctx=ctx, person="Shay", items=[{"transaction_id": str(pix.id)}], replace=True)
    assert "only an expense" in again["problems"][0]["problem"]


async def test_one_row_splits_among_several_people_and_you_keep_the_rest(session, test_user, test_workspace):
    account, group, me, shay = await _world(session, test_user, test_workspace)
    others = {}
    for name in ("Alan", "Leon", "Tato"):
        member = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, name=name)
        session.add(member)
        others[name] = member
    dinner = _tx(test_user, test_workspace, account, "MERCADOLIVRE", amount="52.49")
    bare = _tx(test_user, test_workspace, account, "PADARIA", amount="30.00", day=11)
    session.add_all([dinner, bare])
    await session.commit()
    ctx = _ctx(test_user, test_workspace)
    propose = REGISTRY["propose_split_with_person"].handler
    shares = [
        {"person": "Shay", "percent": 20},
        {"person": "Alan", "percent": 20},
        {"person": "Leon", "percent": 20},
        {"person": "tato", "percent": 20},
    ]
    items = [{"transaction_id": str(dinner.id), "shares": shares}]

    preview = await propose(session=session, ctx=ctx, items=items)
    line = preview["transactions"][0]
    assert "error" not in preview and "applied" not in preview
    assert [s["amount"] for s in line["shares"]] == ["10.50", "10.50", "10.50", "10.50"]
    assert line["person_part"] == "42.00" and line["your_part"] == "10.49"
    assert preview["person"]["id"] is None and "Alan" in preview["person"]["name"]
    assert await _splits(session, dinner.id) == {}

    done = await propose(session=session, ctx=ctx, items=items, apply=True)
    assert done["applied"] is True
    assert await _splits(session, dinner.id) == {
        shay.id: Decimal("10.50"),
        others["Alan"].id: Decimal("10.50"),
        others["Leon"].id: Decimal("10.50"),
        others["Tato"].id: Decimal("10.50"),
        me.id: Decimal("10.49"),
    }
    fractions = await my_share_fractions(session, [dinner], test_workspace.id)
    assert round(fractions[dinner.id], 2) == Decimal("0.20")

    again = await propose(session=session, ctx=ctx, items=items, apply=True)
    assert "already has a split" in again["problems"][0]["problem"]

    # The single-person form still works, and a top-level person is optional only with shares.
    single = await propose(session=session, ctx=ctx, person="Shay", items=[{"transaction_id": str(bare.id), "percent": 50}])
    assert single["transactions"][0]["shares"] == [{"person": "Shay", "amount": "15.00"}]
    assert single["person"]["name"] == "Shay"
    assert "send `person`" in (await propose(session=session, ctx=ctx, items=[{"transaction_id": str(bare.id)}]))["problems"][0]["problem"]


async def test_several_people_on_a_row_must_leave_you_something_and_be_listed_once(session, test_user, test_workspace):
    account, _, _, _ = await _world(session, test_user, test_workspace)
    row = _tx(test_user, test_workspace, account, "JANTAR", amount="100.00")
    session.add(row)
    await session.commit()
    ctx = _ctx(test_user, test_workspace)
    propose = REGISTRY["propose_split_with_person"].handler

    everything = await propose(
        session=session,
        ctx=ctx,
        items=[{"transaction_id": str(row.id), "shares": [{"person": "Shay", "amount": 60}, {"person": "shay", "percent": 40}]}],
    )
    assert "appears twice" in everything["problems"][0]["problem"]

    all_of_it = await propose(
        session=session,
        ctx=ctx,
        items=[{"transaction_id": str(row.id), "shares": [{"person": "Shay", "amount": 100}]}],
    )
    assert "leave something for you" in all_of_it["problems"][0]["problem"]

    no_amount = await propose(session=session, ctx=ctx, items=[{"transaction_id": str(row.id), "shares": [{"person": "Shay"}]}])
    assert "send a percent or an amount" in no_amount["problems"][0]["problem"]

    mixed = await propose(
        session=session,
        ctx=ctx,
        items=[{"transaction_id": str(row.id), "percent": 10, "shares": [{"person": "Shay", "percent": 10}]}],
    )
    assert "not both" in mixed["problems"][0]["problem"]
    assert await _splits(session, row.id) == {}
