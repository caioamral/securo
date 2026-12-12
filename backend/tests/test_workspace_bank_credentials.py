"""A workspace's own Pluggy application (ADR 0100).

The test process sets WORKSPACE_BANK_CREDENTIALS (see conftest), so the
routes are mounted here; the app without it is imported in a subprocess.
"""
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.models.bank_connection import BankConnection
from app.models.workspace_provider_credential import WorkspaceProviderCredential
from app.providers import get_provider
from app.providers.base import ConnectionData
from app.services import provider_settings
from app.services.provider_settings import (
    CREDENTIALS_MARK,
    OWN_CREDENTIALS,
    resolve_for_connection,
    resolve_for_workspace,
    update_workspace_provider,
)

URL = "/api/workspace-bank-credentials"
OWN = {"pluggy_client_id": "own-client-id", "pluggy_client_secret": "own-secret"}


@pytest.fixture
def instance_pluggy():
    """The instance has a Pluggy application of its own, from the environment."""
    current = get_settings()
    before = (current.pluggy_client_id, current.pluggy_client_secret)
    current.pluggy_client_id = "instance-client-id"
    current.pluggy_client_secret = type(current.pluggy_client_secret)("instance-secret")
    yield current
    current.pluggy_client_id, current.pluggy_client_secret = before


@pytest.fixture
def switch_off():
    current = get_settings()
    before = current.workspace_bank_credentials
    current.workspace_bank_credentials = False
    yield
    current.workspace_bank_credentials = before


def _connection(test_user, test_workspace, own: bool, item_id: str = "item-1") -> BankConnection:
    return BankConnection(
        id=uuid.uuid4(),
        user_id=test_user.id,
        workspace_id=test_workspace.id,
        provider="pluggy",
        external_id=item_id,
        institution_name="Banco",
        credentials={"item_id": item_id},
        settings={CREDENTIALS_MARK: OWN_CREDENTIALS} if own else {},
        status="active",
        last_sync_at=datetime.now(timezone.utc),
    )


# --- The switch --------------------------------------------------------------

_ROUTES_SCRIPT = """
import sys
from app.main import app
print("/api/workspace-bank-credentials" in app.openapi()["paths"],
      "app.api.workspace_bank_credentials" in sys.modules)
"""


@pytest.mark.parametrize("value,mounted", [("false", False), ("true", True)])
def test_the_routes_exist_only_with_the_switch(value, mounted):
    env = {**os.environ, "WORKSPACE_BANK_CREDENTIALS": value}
    out = subprocess.run(
        [sys.executable, "-c", _ROUTES_SCRIPT], env=env, capture_output=True, text=True, check=True
    ).stdout.split()
    assert out[-2:] == [str(mounted), str(mounted)]


def test_a_managed_instance_never_has_them():
    assert Settings(workspace_bank_credentials=True).workspace_bank_credentials_enabled
    assert not Settings(workspace_bank_credentials=False).workspace_bank_credentials_enabled
    assert not Settings(
        workspace_bank_credentials=True, managed_instance=True
    ).workspace_bank_credentials_enabled


async def test_info_tells_the_frontend(client):
    assert (await client.get("/api/info")).json()["features"]["workspace_bank_credentials"] is True


# --- The owner's routes ------------------------------------------------------

async def test_the_owner_saves_and_clears_them_and_never_sees_a_value(client, auth_headers, session):
    listed = await client.get(URL, headers=auth_headers)
    assert listed.status_code == 200
    assert listed.json()[0]["name"] == "pluggy"
    assert listed.json()[0]["configured"] is False

    saved = await client.put(f"{URL}/pluggy", headers=auth_headers, json={"values": OWN})
    assert saved.status_code == 200, saved.text
    assert saved.json()["configured"] is True
    assert saved.json()["connections"] == 0
    for value in OWN.values():
        assert value not in saved.text
        assert value not in (await client.get(URL, headers=auth_headers)).text
    stored = (await session.execute(select(WorkspaceProviderCredential.value))).scalars().all()
    assert len(stored) == 2 and not set(stored) & set(OWN.values())

    assert (await client.delete(f"{URL}/pluggy", headers=auth_headers)).status_code == 204
    assert (await client.get(URL, headers=auth_headers)).json()[0]["configured"] is False


@pytest.mark.parametrize(
    "body",
    [
        {"values": {"pluggy_client_id": "only-the-id"}},
        {"values": {**OWN, "pluggy_webhook_secret": "x"}},
        {"values": {**OWN, "pluggy_client_secret": "  "}},
        {"values": OWN, "extra": True},
        {"pluggy_client_id": "flat"},
    ],
)
async def test_a_partial_or_odd_body_is_refused_without_echo(client, auth_headers, session, body):
    response = await client.put(f"{URL}/pluggy", headers=auth_headers, json=body)
    assert response.status_code == 400
    assert "own-secret" not in response.text
    assert (await session.execute(select(WorkspaceProviderCredential))).scalars().all() == []


async def test_only_pluggy_can_be_brought(client, auth_headers):
    body = {"values": {"enable_banking_app_id": "a", "enable_banking_private_key": "b"}}
    assert (await client.put(f"{URL}/enable_banking", headers=auth_headers, json=body)).status_code == 400
    assert (await client.delete(f"{URL}/enable_banking", headers=auth_headers)).status_code == 404


async def test_a_member_who_is_not_the_owner_is_refused(client, viewer_auth_headers):
    assert (await client.get(URL, headers=viewer_auth_headers)).status_code == 403
    assert (await client.put(f"{URL}/pluggy", headers=viewer_auth_headers, json={"values": OWN})).status_code == 403
    assert (await client.delete(f"{URL}/pluggy", headers=viewer_auth_headers)).status_code == 403


async def test_an_editor_is_refused_too(client, session, test_workspace):
    import bcrypt

    from app.models.user import User
    from app.models.workspace import WorkspaceMember

    editor = User(
        id=uuid.uuid4(), email="editor-creds@example.com",
        hashed_password=bcrypt.hashpw(b"editorpass123", bcrypt.gensalt()).decode(),
        is_active=True, is_superuser=False, is_verified=True,
    )
    session.add(editor)
    await session.flush()
    session.add(WorkspaceMember(id=uuid.uuid4(), workspace_id=test_workspace.id, user_id=editor.id, role="editor"))
    await session.commit()
    login = await client.post(
        "/api/auth/login",
        data={"username": "editor-creds@example.com", "password": "editorpass123"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}", "X-Workspace-Id": str(test_workspace.id)}
    assert (await client.put(f"{URL}/pluggy", headers=headers, json={"values": OWN})).status_code == 403


# --- Which credentials are used ---------------------------------------------

async def test_a_workspace_with_its_own_uses_them_and_the_others_the_instances(
    session, test_workspace, instance_pluggy
):
    other = uuid.uuid4()
    assert (await resolve_for_workspace(session, test_workspace.id)).pluggy_client_id == "instance-client-id"
    await update_workspace_provider(session, test_workspace.id, "pluggy", OWN)
    own = await resolve_for_workspace(session, test_workspace.id)
    assert own.pluggy_client_id == "own-client-id"
    assert own.pluggy_client_secret.get_secret_value() == "own-secret"
    assert (await resolve_for_workspace(session, other)).pluggy_client_id == "instance-client-id"
    # The instance's settings themselves are left as they were.
    assert get_settings().pluggy_client_id == "instance-client-id"


async def test_with_the_switch_off_every_workspace_uses_the_instances(
    session, test_workspace, instance_pluggy, switch_off
):
    session.add_all(
        WorkspaceProviderCredential(workspace_id=test_workspace.id, key=k, value=provider_settings.encrypt(v))
        for k, v in OWN.items()
    )
    await session.commit()
    assert (await resolve_for_workspace(session, test_workspace.id)).pluggy_client_id == "instance-client-id"
    assert await provider_settings.own_providers(session, test_workspace.id) == set()


async def test_a_connection_runs_on_the_application_it_was_made_on(
    session, test_user, test_workspace, instance_pluggy
):
    await update_workspace_provider(session, test_workspace.id, "pluggy", OWN)
    made_before = _connection(test_user, test_workspace, own=False)
    made_on_own = _connection(test_user, test_workspace, own=True, item_id="item-2")
    session.add_all([made_before, made_on_own])
    await session.commit()

    assert (await resolve_for_connection(session, made_before)).pluggy_client_id == "instance-client-id"
    assert (await resolve_for_connection(session, made_on_own)).pluggy_client_id == "own-client-id"

    # Its credentials gone, it never falls back to the instance's: the item
    # lives on the workspace's application.
    await provider_settings.clear_workspace_provider(session, test_workspace.id, "pluggy")
    gone = await resolve_for_connection(session, made_on_own)
    assert gone.pluggy_client_id == ""
    with pytest.raises(ValueError):
        get_provider("pluggy", settings=gone)


async def test_providers_list_counts_the_workspaces_own(client, auth_headers, session, test_workspace):
    def pluggy(response):
        return next(p for p in response.json()["providers"] if p["name"] == "pluggy")

    current = get_settings()
    before = current.pluggy_client_id
    current.pluggy_client_id = ""
    try:
        assert pluggy(await client.get("/api/connections/providers", headers=auth_headers))["configured"] is False
        await update_workspace_provider(session, test_workspace.id, "pluggy", OWN)
        assert pluggy(await client.get("/api/connections/providers", headers=auth_headers))["configured"] is True
    finally:
        current.pluggy_client_id = before


async def test_connect_token_uses_the_workspaces_own(client, auth_headers, session, test_workspace, instance_pluggy):
    from app.providers.base import ConnectTokenData
    from app.providers.pluggy import PluggyProvider

    used = []

    async def create_connect_token(self, client_user_id, item_id=None):
        used.append(self.settings.pluggy_client_id)
        return ConnectTokenData(access_token="tok")

    await update_workspace_provider(session, test_workspace.id, "pluggy", OWN)
    with patch.object(PluggyProvider, "create_connect_token", create_connect_token):
        response = await client.post("/api/connections/connect-token", headers=auth_headers, json={"provider": "pluggy"})
    assert response.status_code == 200, response.text
    assert used == ["own-client-id"]


async def test_a_reconnect_token_uses_the_connections_application(
    client, auth_headers, session, test_user, test_workspace, instance_pluggy
):
    from app.providers.base import ConnectTokenData
    from app.providers.pluggy import PluggyProvider

    used = []

    async def create_connect_token(self, client_user_id, item_id=None):
        used.append((self.settings.pluggy_client_id, item_id))
        return ConnectTokenData(access_token="tok")

    await update_workspace_provider(session, test_workspace.id, "pluggy", OWN)
    made_before = _connection(test_user, test_workspace, own=False)
    session.add(made_before)
    await session.commit()
    with patch.object(PluggyProvider, "create_connect_token", create_connect_token):
        response = await client.post(f"/api/connections/{made_before.id}/reconnect-token", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert used == [("instance-client-id", "item-1")]


async def _callback(session, test_user, test_workspace, **kwargs):
    from app.services.connection_service import handle_oauth_callback

    used = []
    provider = AsyncMock()
    provider.handle_oauth_callback = AsyncMock(return_value=ConnectionData(
        external_id=kwargs.pop("item_id", "item-new"), institution_name="Banco",
        credentials={"item_id": "item-new"}, accounts=[],
    ))

    def fake_get_provider(name, settings):
        used.append(settings.pluggy_client_id)
        return provider

    with patch("app.services.connection_service.get_provider", side_effect=fake_get_provider), \
         patch("app.services.connection_service.detect_transfer_pairs", new_callable=AsyncMock):
        connection = await handle_oauth_callback(
            session, test_workspace.id, test_user.id, "item-new", "pluggy", **kwargs
        )
    return connection, used


async def test_a_new_connection_is_made_on_the_workspaces_own_and_marked(
    session, test_user, test_workspace, instance_pluggy
):
    await update_workspace_provider(session, test_workspace.id, "pluggy", OWN)
    connection, used = await _callback(session, test_user, test_workspace)
    assert used[0] == "own-client-id"
    assert connection.settings[CREDENTIALS_MARK] == OWN_CREDENTIALS
    assert (await resolve_for_connection(session, connection)).pluggy_client_id == "own-client-id"


async def test_without_its_own_a_new_connection_is_the_instances_unmarked(
    session, test_user, test_workspace, instance_pluggy
):
    connection, used = await _callback(session, test_user, test_workspace)
    assert used[0] == "instance-client-id"
    assert CREDENTIALS_MARK not in (connection.settings or {})


async def test_a_reconnect_stays_on_the_connections_application(
    session, test_user, test_workspace, instance_pluggy
):
    await update_workspace_provider(session, test_workspace.id, "pluggy", OWN)
    made_before = _connection(test_user, test_workspace, own=False)
    session.add(made_before)
    await session.commit()
    connection, used = await _callback(
        session, test_user, test_workspace, reconnect_connection_id=made_before.id
    )
    assert connection.id == made_before.id
    assert used[0] == "instance-client-id"
    assert CREDENTIALS_MARK not in (connection.settings or {})


async def test_status_counts_the_connections_on_the_workspaces_own(
    client, auth_headers, session, test_user, test_workspace
):
    await update_workspace_provider(session, test_workspace.id, "pluggy", OWN)
    session.add_all([
        _connection(test_user, test_workspace, own=True),
        _connection(test_user, test_workspace, own=False, item_id="item-2"),
    ])
    await session.commit()
    assert (await client.get(URL, headers=auth_headers)).json()[0]["connections"] == 1


# --- The webhook ---------------------------------------------------------------

async def test_a_webhook_from_the_workspaces_application_reaches_its_connection(
    session, test_user, test_workspace, instance_pluggy
):
    from app.services import pluggy_webhook_service as webhook

    await update_workspace_provider(session, test_workspace.id, "pluggy", OWN)
    own = _connection(test_user, test_workspace, own=True, item_id="item-own")
    made_before = _connection(test_user, test_workspace, own=False, item_id="item-instance")
    session.add_all([own, made_before])
    await session.commit()

    def note(item_id, client_id):
        return webhook.Notification(event="item/updated", event_id=str(uuid.uuid4()), item_id=item_id, client_id=client_id)

    async def connections_for(item_id, client_id):
        work = await webhook.work_for(session, note(item_id, client_id), "instance-client-id")
        return [w.args[0] for w in work]

    assert await connections_for("item-own", "own-client-id") == [str(own.id)]
    assert await connections_for("item-own", "instance-client-id") == []
    assert await connections_for("item-instance", "instance-client-id") == [str(made_before.id)]
    assert await connections_for("item-instance", "own-client-id") == []
    assert await connections_for("item-own", "someone-else") == []
    # No client id named: followed, as before.
    assert await connections_for("item-own", None) == [str(own.id)]


async def test_the_status_refresh_reads_the_item_on_its_application(
    session, test_user, test_workspace, instance_pluggy
):
    from app.services import pluggy_webhook_service as webhook

    await update_workspace_provider(session, test_workspace.id, "pluggy", OWN)
    own = _connection(test_user, test_workspace, own=True)
    session.add(own)
    await session.commit()
    used = []

    def fake_get_provider(name, settings):
        used.append(settings.pluggy_client_id)
        provider = AsyncMock()
        provider.get_item = AsyncMock(return_value={"status": "UPDATED"})
        return provider

    with patch("app.services.pluggy_webhook_service.get_provider", side_effect=fake_get_provider):
        await webhook.refresh_item_status(session, own.id, "item/error")
    assert used == ["own-client-id"]


# --- Pluggy's API key ----------------------------------------------------------

async def test_two_applications_keep_their_api_keys_side_by_side():
    from app.providers.pluggy import PluggyProvider

    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append(body["clientId"])
        return httpx.Response(200, json={"apiKey": body["clientId"] + "-key"})

    client_type = httpx.AsyncClient

    def client_factory(**kwargs):
        return client_type(transport=httpx.MockTransport(respond), **kwargs)

    base = get_settings()
    first = base.model_copy(update={"pluggy_client_id": "app-a", "pluggy_client_secret": type(base.pluggy_client_secret)("sa")})
    second = base.model_copy(update={"pluggy_client_id": "app-b", "pluggy_client_secret": type(base.pluggy_client_secret)("sb")})
    PluggyProvider._api_keys.clear()
    with patch("app.providers.pluggy.httpx.AsyncClient", side_effect=client_factory):
        for settings in (first, second, first, second):
            key = await PluggyProvider(settings=settings)._ensure_api_key()
            assert key == settings.pluggy_client_id + "-key"
    assert requests == ["app-a", "app-b"]
    PluggyProvider._api_keys.clear()
