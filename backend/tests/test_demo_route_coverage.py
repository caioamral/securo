"""Every API route has a decision for the public demo (ADR 0101).

The demo's guard is deny by default, so a route added later is closed to a
demo visitor until someone opens it. That is the safe side, but it is also
silent: a new page answers "not available in the demo" and nobody notices.
This test makes the decision explicit. A route is decided when it is

- open to the demo (`demo_guard.allows`),
- refused by name (`demo_guard.denied`), or
- in an area listed in `CLOSED_AREAS` below, with the reason.

A route in an area none of these cover fails here. Open it in
`app/core/demo_guard.py` when a visitor should see it (and give the demo the
data it shows, in `app/services/demo_service.py`), or add its area here when
it must stay closed.

A new route inside an area that is already open (transactions, budgets,
forecast, ...) reaches the demo with no change. When such a route calls out,
costs money or touches the whole instance, add it to `_DENIED` in the guard.
"""
import re

import pytest

from app.core.demo_guard import allows, denied
from app.main import app

METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}

#: Areas (the segment after `/api/`) that stay closed to a demo, apart from
#: the reads `_ALLOWED` opens by name.
CLOSED_AREAS: dict[str, str] = {
    "access-log": "the record of administrative actions",
    "access-tokens": "the account's own credentials",
    "admin": "instance administration (the display settings every page reads are open)",
    "agents": "LLM costs",
    "auth": "signing in and the account's security (logout is open)",
    "backups": "backups and restores of the workspace",
    "category-fallback": "an agent: LLM costs",
    "connections": "bank connections call providers (listing them is open)",
    "demo": "starting a demo, which a demo session has no need for",
    "document-ai": "document reading: LLM costs and stored files",
    "export": "exports of the workspace",
    "fx-rates": "refreshing rates calls the provider (the status is open)",
    "import-logs": "undoing imports, which a demo cannot make",
    "invitations": "joining other workspaces",
    "invoice-schedules": "the invoices module, off in a demo workspace",
    "invoices": "the invoices module, off in a demo workspace",
    "operator": "the operator of a managed instance",
    "plugins": "plugins run code and call out",
    "products": "the invoices module, off in a demo workspace",
    "public": "shared invoice links, outside any session",
    "setup": "the instance's first run (its status is open)",
    "users": "other accounts and the account's address (its own preferences are open)",
    "webhooks": "called by providers, never by a session",
    "workspaces": "managing workspaces and members (reading the current one is open)",
    "workspace-bank-credentials": "a workspace's own bank provider secrets (ADR 0109)",
}

_PARAM = re.compile(r"\{[^}]+\}")


def _concrete(path: str) -> str:
    return _PARAM.sub("00000000-0000-0000-0000-000000000001", path)


def _routes() -> list[tuple[str, str]]:
    return sorted(
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if path.startswith("/api/")
        for method in operations
        if method.upper() in METHODS
    )


ROUTES = _routes()


def test_the_walk_finds_the_routes():
    assert len(ROUTES) > 300, f"only found {len(ROUTES)} routes"


@pytest.mark.parametrize("method,path", ROUTES, ids=[f"{m} {p}" for m, p in ROUTES])
def test_every_route_has_a_demo_decision(method, path):
    concrete = _concrete(path)
    if allows(method, concrete) or denied(method, concrete):
        return
    area = path.split("/")[2]
    assert area in CLOSED_AREAS, (
        f"{method} {path} has no decision for the public demo. Open it in "
        "app/core/demo_guard.py (and seed what it shows in demo_service.py), "
        f"or add {area!r} to CLOSED_AREAS here with the reason it stays closed."
    )


def test_a_closed_area_is_not_also_open():
    """An area listed as closed whose every route is open is a stale entry."""
    by_area: dict[str, list[bool]] = {}
    for method, path in ROUTES:
        by_area.setdefault(path.split("/")[2], []).append(allows(method, _concrete(path)))
    stale = [area for area in CLOSED_AREAS if by_area.get(area) and all(by_area[area])]
    assert not stale, f"closed areas whose routes are all open to the demo: {stale}"
