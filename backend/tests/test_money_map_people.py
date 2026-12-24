"""The Money Map with the people in it: what was paid for others and what they
paid back, a node each (ADR 0230)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.group import Group, GroupMember
from app.models.group_settlement import GroupSettlement
from app.models.reimbursement_allocation import ReimbursementAllocation
from app.models.transaction_split import TransactionSplit
from app.services.cash_plan_service import build_cash_plan
from app.services.money_map_service import build_money_map, node_transactions
from app.services.rule_people_service import PEOPLE_GROUP_NOTE
from tests.test_money_map_forecast import _scene

ZERO = Decimal("0")
START, END, TODAY = date(2026, 11, 1), date(2026, 11, 30), date(2026, 11, 18)
GROUPS = ("income", "expenses", "contributions", "withdrawals", "moved_in", "moved_out", "paid_back", "advanced")


class _People:
    """Groups of people, and rows split or settled with them."""

    def __init__(self, session, user_id, ws):
        self.session, self.user_id, self.ws = session, user_id, ws

    async def group(self, *names, **member):
        group = Group(id=uuid.uuid4(), user_id=self.user_id, workspace_id=self.ws.id, name=f"Group {names}",
                      notes=PEOPLE_GROUP_NOTE if "pays_on_day" in member else None)
        self.session.add(group)
        await self.session.flush()
        members = [
            GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=self.ws.id, name=name, is_self=name == "Me",
                        **({} if name == "Me" else member))
            for name in ("Me", *names)
        ]
        self.session.add_all(members)
        await self.session.flush()
        return members

    async def split(self, tx, *shares):
        await self.session.flush()
        self.session.add_all([
            TransactionSplit(id=uuid.uuid4(), transaction_id=tx.id, workspace_id=self.ws.id, group_member_id=member.id,
                             share_amount=Decimal(amount))
            for member, amount in shares
        ])

    async def settle(self, tx, member, me, amount):
        await self.session.flush()
        self.session.add(GroupSettlement(
            id=uuid.uuid4(), group_id=member.group_id, workspace_id=self.ws.id, from_member_id=member.id,
            to_member_id=me.id, amount=Decimal(amount), currency="BRL", date=tx.date, receiver_transaction_id=tx.id,
        ))


async def _both(session, ws, **kw):
    """The map with and without the people, after checking that both close."""
    out = []
    for scope in ("mine", "all"):
        report = await build_money_map(session, ws.id, START, END, reference_date=TODAY, scope=scope, **kw)
        for group in GROUPS:
            nodes = [n for n in report.nodes if n.group == group]
            assert sum((n.amount for n in nodes), ZERO) == getattr(report, group), group
            for node in nodes:
                opened = await node_transactions(
                    session, ws.id, START, END, group, node.key, reference_date=TODAY, scope=scope, **kw
                )
                assert opened.total == node.amount
                assert sum((r.amount for r in opened.forecast), ZERO) == node.forecast
                assert sum((t.amount for t in opened.transactions), ZERO) == node.amount - node.forecast
                assert len(opened.transactions) == node.count
        assert report.result == report.income + report.paid_back - report.expenses - report.advanced
        if report.forecast:
            plan = await build_cash_plan(session, ws.id, months=2, reference_date=TODAY)
            steps = sum((line.amount for line in report.forecast.bridge), ZERO)
            assert report.result + steps == report.forecast.cash_result == plan.months[0].result
            assert "other" not in {line.key for line in report.forecast.bridge}
        out.append(report)
    mine, everything = out
    # The person's own side is the same whatever the scope.
    assert [n for n in everything.nodes if n.group not in ("paid_back", "advanced")] == mine.nodes
    assert (mine.paid_back, mine.advanced) == (ZERO, ZERO)
    return mine, everything


def _people_of(report):
    return {(n.group, n.name): n.amount for n in report.nodes if n.group in ("paid_back", "advanced")}


@pytest.mark.asyncio
async def test_each_person_has_what_was_paid_for_them_and_what_they_paid_back(session):
    user_id, ws, _, _, card, _, tx, *_ = await _scene(session)
    people = _People(session, user_id, ws)
    me, ana, bruno = await people.group("Ana", "Bruno")
    # The same name in another group is the same person.
    _, ana_again = await people.group("ana ")
    await people.split(tx("DINNER", "100.00", date(2026, 11, 8), "fun", account=card), (me, "33.34"), (ana, "33.33"), (bruno, "33.33"))
    await people.split(tx("ONLY HERS", "60.00", date(2026, 11, 9)), (ana_again, "60.00"))
    await people.settle(tx("PIX", "80.00", date(2026, 11, 12), kind="credit"), ana, me, "50.00")
    await session.commit()

    mine, everything = await _both(session, ws)

    assert _people_of(mine) == {}
    assert _people_of(everything) == {
        ("advanced", "Ana"): Decimal("93.33"), ("advanced", "Bruno"): Decimal("33.33"),
        ("paid_back", "Ana"): Decimal("50.00"),
    }
    # What came with no settlement stays the person's own.
    assert mine.income == Decimal("10030.00") and mine.expenses == Decimal("33.34")
    assert everything.result == mine.result + Decimal("50.00") - Decimal("126.66")


@pytest.mark.asyncio
async def test_a_refund_of_a_split_purchase_takes_off_what_was_advanced(session):
    user_id, ws, *_, tx, _, _ = await _scene(session)
    people = _People(session, user_id, ws)
    me, ana = await people.group("Ana")
    await people.split(tx("SHOES", "100.00", date(2026, 11, 8), "fun"), (me, "50.00"), (ana, "50.00"))
    await people.split(tx("SHOES BACK", "40.00", date(2026, 11, 10), "fun", "credit"), (me, "20.00"), (ana, "20.00"))
    await session.commit()

    _, everything = await _both(session, ws)

    assert _people_of(everything) == {("advanced", "Ana"): Decimal("30.00")}


@pytest.mark.asyncio
async def test_a_linked_reimbursement_names_no_one_and_is_on_both_sides(session):
    user_id, ws, *_, tx, _, _ = await _scene(session)
    dinner = tx("DINNER", "300.00", date(2026, 11, 8), "fun")
    back = tx("PIX", "200.00", date(2026, 11, 9), kind="credit")
    await session.flush()
    session.add(ReimbursementAllocation(
        id=uuid.uuid4(), workspace_id=ws.id, anchor_id=dinner.id, counterpart_id=back.id, amount=Decimal("200.00")
    ))
    await session.commit()

    mine, everything = await _both(session, ws)

    assert mine.expenses == Decimal("100.00")
    assert _people_of(everything) == {
        ("advanced", None): Decimal("200.00"), ("paid_back", None): Decimal("200.00"),
    }
    assert {n.key for n in everything.nodes if n.group in ("paid_back", "advanced")} == {"reimbursed"}
    assert everything.result == mine.result


@pytest.mark.asyncio
async def test_to_the_end_of_the_month_people_are_in_the_forecast_and_out_of_the_bridge(session):
    """What a person pays on their day, and their part of the installment and
    of the subscription still to fall on the card."""
    user_id, ws, _, _, card, _, tx, *_ = await _scene(session)
    people = _People(session, user_id, ws)
    me, ana = await people.group("Ana", pays_on_day=25)
    owed = tx("MARKET", "90.00", date(2026, 11, 8), "groceries")
    await people.split(owed, (me, "45.00"), (ana, "45.00"))
    phone = tx(
        "PHONE", "100.00", date(2026, 10, 24), "fun", account=card, installment_number=1, total_installments=3,
        installment_purchase_date=date(2026, 10, 24),
    )
    await people.split(phone, (me, "40.00"), (ana, "60.00"))
    for month in (6, 7, 8, 9, 10):
        await people.split(
            tx("NETFLIX", "30.00", date(2026, month, 22), "fun", account=card), (me, "15.00"), (ana, "15.00")
        )
    await people.settle(tx("PIX", "20.00", date(2026, 11, 12), kind="credit"), ana, me, "20.00")
    await session.commit()

    mine, everything = await _both(session, ws, forecast=True)

    reasons = {line.key: line.amount for line in mine.forecast.bridge}
    assert reasons["people"] and "people" not in {line.key for line in everything.forecast.bridge}
    opened = await node_transactions(
        session, ws.id, START, END, "advanced", reference_date=TODAY, forecast=True, scope="all"
    )
    assert {(r.kind, r.amount, r.on_card) for r in opened.forecast} == {
        ("installment", Decimal("60.00"), True), ("subscription", Decimal("15.00"), True),
    }
    paid = await node_transactions(
        session, ws.id, START, END, "paid_back", reference_date=TODAY, forecast=True, scope="all"
    )
    assert [r.date for r in paid.forecast] == [date(2026, 11, 25)] and paid.total > Decimal("20.00")
    assert everything.forecast.advanced == Decimal("75.00")
    assert everything.forecast.result_today == (
        await build_money_map(session, ws.id, START, END, reference_date=TODAY, scope="all")
    ).result


@pytest.mark.asyncio
async def test_a_choice_of_accounts_keeps_only_their_people(session):
    user_id, ws, checking, _, card, _, tx, *_ = await _scene(session)
    people = _People(session, user_id, ws)
    me, ana = await people.group("Ana")
    await people.split(tx("A", "10.00", date(2026, 11, 8), "fun", account=card), (ana, "10.00"))
    await people.split(tx("B", "70.00", date(2026, 11, 8), "fun"), (ana, "70.00"))
    await session.commit()

    report = await build_money_map(session, ws.id, START, END, [card.id], TODAY, scope="all")

    assert report.advanced == Decimal("10.00")


@pytest.mark.asyncio
async def test_with_no_one_to_share_with_the_two_scopes_are_the_same(session):
    _, ws, *_, tx, _, _ = await _scene(session)
    tx("MARKET", "300.00", date(2026, 11, 8), "groceries")
    await session.commit()

    mine, everything = await _both(session, ws, forecast=True)

    assert everything.model_dump(exclude={"scope"}) == mine.model_dump(exclude={"scope"})
