"""A new workspace starts with its country's rule packs (ADR 0103)."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models.category import Category
from app.models.rule import Rule
from app.services import workspace_service
from app.services.rule_engine import evaluate_conditions
from app.services.rule_packs import RulePack, built_in_packs, default_packs_for, get_pack


def _pack(code: str) -> RulePack:
    pack = get_pack(code)
    assert pack is not None
    return pack


async def _rules(session, workspace_id) -> list[Rule]:
    return list((await session.execute(select(Rule).where(Rule.workspace_id == workspace_id))).scalars())


def test_default_packs_by_language():
    assert default_packs_for("pt-BR") == ("BR", "BR_MERCHANTS")
    assert default_packs_for("pt_br") == ("BR", "BR_MERCHANTS")
    assert default_packs_for("en-US") == ("US",)
    assert default_packs_for("en") == ()
    assert default_packs_for(None) == ()


def test_merchant_pack_is_listed_with_brazils_flag():
    pack = get_pack("BR_MERCHANTS")
    assert pack is not None
    assert pack.source == "securo/rules-br-merchants"
    assert pack.flag == _pack("BR").flag
    assert "BR_MERCHANTS" in built_in_packs()


@pytest.mark.asyncio
async def test_portuguese_workspace_starts_with_brazil_packs(session, test_user):
    workspace = await workspace_service.create_workspace(
        session, name="Casa", creator=test_user, locale="pt-BR"
    )
    rules = await _rules(session, workspace.id)
    sources = {r.source for r in rules}
    assert "securo/rules-br" in sources
    assert "securo/rules-br-merchants" in sources
    from_merchants = [r for r in rules if r.source == "securo/rules-br-merchants"]
    # A rule the workspace already has by name is left alone: the streaming rule
    # of the BR pack (installed first) carries the same, broader, patterns.
    shared = {r.name for r in _pack("BR").rules} & {r.name for r in _pack("BR_MERCHANTS").rules}
    assert len(from_merchants) == len(_pack("BR_MERCHANTS").rules) - len(shared)

    # Every pack rule points at one of this workspace's categories.
    category_ids = {
        str(c.id)
        for c in (await session.execute(select(Category).where(Category.workspace_id == workspace.id))).scalars()
    }
    for rule in from_merchants:
        assert all(a["value"] in category_ids for a in rule.actions if a["op"] == "set_category")


@pytest.mark.asyncio
async def test_english_workspace_gets_no_country_pack(session, test_user):
    workspace = await workspace_service.create_workspace(session, name="Home", creator=test_user, locale="en")
    rules = await _rules(session, workspace.id)
    assert rules  # the universal rules
    assert not any(r.source for r in rules)


@pytest.mark.parametrize(
    "description,expected",
    [
        ("IFD*RESTAURANTE SABOR", "food"),
        ("PADARIA PAO QUENTE", "food"),
        ("SUPERMERCADO KOCH LTDA", "groceries"),
        ("DROGASIL 1234", "health"),
        ("AUTO POSTO SAO JORGE", "transport"),
        ("UBER *TRIP HELP.UBER.COM", "transport"),
        ("NETFLIX.COM", "subscriptions"),
        ("MERCADOLIVRE*LOJA", "shopping"),
        ("BARBEARIA DO ZE", "personal_care"),
        ("UBER EATS", None),
        ("PIX ENVIADO JOAO ARAUJO", None),
        ("PAGAMENTO FATURA", None),
    ],
)
def test_merchant_pack_matches(description, expected):
    tx = SimpleNamespace(
        description=description, amount=-10, type="debit", payee=None, notes=None, date=None,
        status="posted", payee_id=None, account_id=None, raw_data=None, provider_category=None,
        category_id=None, currency="BRL",
    )
    got = None
    for rule in sorted(_pack("BR_MERCHANTS").rules, key=lambda r: r.priority):
        template = rule.template()
        if evaluate_conditions(template["conditions_op"], template["conditions"], tx):  # ty: ignore[invalid-argument-type]
            got = next(iter(rule.category_keys()))
            break
    assert got == expected
