"""The Brazilian category pack (scripts/apply_br_categories.py) stays well formed."""
import json
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
PACK = json.loads((BACKEND / "scripts" / "data" / "br_categories.json").read_text(encoding="utf-8"))["groups"]
ICONS_TS = (BACKEND.parent / "frontend" / "src" / "lib" / "category-icons.ts").read_text(encoding="utf-8")
KNOWN_ICONS = set(re.findall(r"'([a-z0-9-]+)'", ICONS_TS))

TRANSFER_GROUPS = {"Transferências entre contas próprias", "Pagamento de cartão", "Investimentos"}


def test_pack_size():
    assert len(PACK) == 21
    assert sum(len(g["categories"]) for g in PACK) == 119


def test_group_names_are_unique():
    names = [g["name"].casefold() for g in PACK]
    assert len(names) == len(set(names))


def test_no_repeated_category_name_inside_a_group():
    for group in PACK:
        assert len(group["categories"]) == len(set(group["categories"])), group["name"]


def test_fields_fit_the_columns():
    for group in PACK:
        assert re.fullmatch(r"#[0-9A-Fa-f]{6}", group["color"]), group["name"]
        assert group["icon"] in KNOWN_ICONS, f'{group["name"]}: unknown icon {group["icon"]}'
        assert len(group["name"]) <= 100
        assert all(0 < len(name) <= 100 for name in group["categories"])


def test_only_money_movement_groups_are_transfers():
    flagged = {g["name"] for g in PACK if g["treat_as_transfer"]}
    assert flagged == TRANSFER_GROUPS
