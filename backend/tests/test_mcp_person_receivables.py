"""The assistant reads what people owe you in the cash plan (ADR 0175)."""

import mcp_server.tools  # noqa: F401
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.test_person_receivables import TODAY, _owing
from tests.test_rule_people_actions import _world


async def test_the_tools_read_the_day_and_the_receivables(session, test_user, test_workspace, monkeypatch):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    await _owing(session, test_user, test_workspace, account, shay, ["700.00"])
    await session.commit()
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)

    groups = await REGISTRY["list_groups"].handler(session=session, ctx=ctx)
    assert {m["name"]: m["pays_on_day"] for m in groups["items"][0]["members"]}["Shay"] == 5
    assert "pays_on_day" in REGISTRY["list_groups"].description
    assert "receivables_without_date" in REGISTRY["get_cash_plan"].description
    assert "every such day" in REGISTRY["get_cash_plan"].description
    assert "awaiting" in REGISTRY["get_free_to_spend"].description

    monkeypatch.setattr("app.services.cash_plan_service.app_today", lambda: TODAY)
    plan = await REGISTRY["get_cash_plan"].handler(session=session, ctx=ctx, months=2)
    december = next(m for m in plan["months"] if m["month"] == "2026-12-01")
    assert any(line["name"] == "Shay" for line in december["sheet"])
    assert plan["receivables_without_date"] == []


async def test_the_plan_tells_each_month_how_much_of_its_income_is_from_people(
    session, test_user, test_workspace, monkeypatch
):
    from datetime import date

    from tests.test_person_receivables import _installments

    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    shay.charges_until_day = 30
    await _installments(
        session, test_user, test_workspace, account, shay, (date(2026, 11, 10), date(2026, 12, 10))
    )
    await session.commit()
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)
    monkeypatch.setattr("app.services.cash_plan_service.app_today", lambda: TODAY)

    plan = await REGISTRY["get_cash_plan"].handler(session=session, ctx=ctx, months=3)

    assert {m["month"]: m["from_people"] for m in plan["months"]} == {
        "2026-11-01": "0.00",
        "2026-12-01": "200.00",
        "2027-01-01": "200.00",
    }


async def test_a_person_s_days_are_proposed_then_set_only_with_apply(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    await session.commit()
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)
    propose = REGISTRY["propose_set_person_schedule"].handler

    assert REGISTRY["propose_set_person_schedule"].is_proposal
    preview = await propose(session=session, ctx=ctx, person="shay", pays_on_day=5, charges_until_day=30)
    assert preview["kind"] == "set_person_schedule"
    assert preview["person"]["name"] == "Shay"
    assert preview["changes"] == {
        "pays_on_day": {"from": None, "to": 5},
        "charges_until_day": {"from": None, "to": 30},
    }
    await session.refresh(shay)
    assert shay.pays_on_day is None  # a preview writes nothing

    done = await propose(session=session, ctx=ctx, person=str(shay.id), pays_on_day=5, charges_until_day=30, apply=True)
    assert done["applied"] is True
    await session.refresh(shay)
    assert (shay.pays_on_day, shay.charges_until_day) == (5, 30)

    # Only what is sent changes; null clears.
    await propose(session=session, ctx=ctx, person="Shay", charges_until_day=None, apply=True)
    await session.refresh(shay)
    assert (shay.pays_on_day, shay.charges_until_day) == (5, None)


async def test_the_card_bill_cutoff_replaces_the_closing_day(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day, shay.charges_until_day = 5, 30
    await session.commit()
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)
    propose = REGISTRY["propose_set_person_schedule"].handler

    done = await propose(session=session, ctx=ctx, person="Shay", charges_by_card_bill=True, apply=True)

    assert done["changes"] == {
        "charges_until_day": {"from": 30, "to": None},
        "charges_by_card_bill": {"from": False, "to": True},
    }
    await session.refresh(shay)
    assert (shay.charges_until_day, shay.charges_by_card_bill) == (None, True)
    groups = await REGISTRY["list_groups"].handler(session=session, ctx=ctx)
    assert {m["name"]: m["charges_by_card_bill"] for m in groups["items"][0]["members"]}["Shay"] is True
    assert "error" in await propose(
        session=session, ctx=ctx, person="Shay", charges_until_day=30, charges_by_card_bill=True
    )


async def test_a_person_s_days_refuse_what_makes_no_sense(session, test_user, test_workspace):
    account, _, me, shay = await _world(session, test_user, test_workspace)
    await session.commit()
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)
    propose = REGISTRY["propose_set_person_schedule"].handler

    assert "error" in await propose(session=session, ctx=ctx, person="Shay")
    assert "error" in await propose(session=session, ctx=ctx, person="Shay", pays_on_day=32)
    assert "error" in await propose(session=session, ctx=ctx, person="Nobody", pays_on_day=5)
    assert "error" in await propose(session=session, ctx=ctx, person="Eu", pays_on_day=5)
    assert "error" in await propose(session=session, ctx=ctx, person="Shay", charges_until_day=30)
    viewer = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True, role="viewer")
    refused = await propose(session=session, ctx=viewer, person="Shay", pays_on_day=5, apply=True)
    assert "applied" not in refused
    await session.refresh(shay)
    assert shay.pays_on_day is None


async def test_the_budget_report_carries_the_settlements_with_people(session, test_user, test_workspace, monkeypatch):
    from tests.test_budget_report_settlements import TODAY as REPORT_TODAY
    from tests.test_budget_report_settlements import _shay

    await _shay(session, test_user, test_workspace)
    await session.commit()
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)
    monkeypatch.setattr("app.services.budget_report_service.app_today", lambda: REPORT_TODAY)

    report = await REGISTRY["get_budget_report"].handler(session=session, ctx=ctx, month="2026-12-01", months=3)

    shay = next(p for p in report["settlements"] if p["name"] == "Shay")
    assert shay["pays_on_day"] == 5
    assert [m["month"] for m in shay["months"]] == ["2026-10-01", "2026-11-01", "2026-12-01"]
    assert float(shay["months"][1]["received"]) == 200.0
    assert float(shay["still_missing"]) == 200.0
    assert "settlements" in REGISTRY["get_budget_report"].description


async def test_the_assistant_reads_what_counts_in_a_balance_and_what_is_to_come(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    await _owing(session, test_user, test_workspace, account, shay, ["700.00"])
    await session.commit()
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)

    out = await REGISTRY["get_people_breakdown"].handler(session=session, ctx=ctx)

    [person] = out["people"]
    assert person["name"] == "Shay" and person["balance"] == "700.00"
    assert [i["amount"] for i in person["items"]] == ["700.00"]
    assert "ADR 0209" in REGISTRY["get_people_breakdown"].description
