"""Write-only instance credentials and uncached runtime resolution."""

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.services.crypto import decrypt, encrypt
from app.core.config import Settings, get_settings
from app.core.database import async_session_maker
from app.models.app_settings import AppSetting
from app.providers.credentials import (
    PROVIDER_FIELDS,
    SECRET_FIELDS,
    SETTING_FIELDS,
    field_present,
    is_configured,
)
from app.providers.enable_banking import enable_banking_redirect_uri


class SecretStorageUnavailable(ValueError):
    """SECRET_KEY is too weak to encrypt saved credentials."""


def can_store_secrets() -> bool:
    # Both published development defaults are shorter than 32 characters.
    return len(get_settings().secret_key.get_secret_value().strip()) >= 32


async def _overrides(session: AsyncSession) -> dict[str, str]:
    rows = await session.execute(
        select(AppSetting.key, AppSetting.value).where(AppSetting.key.in_(SETTING_FIELDS))
    )
    return {key: value for key, value in rows.all()}


def _resolve(overrides: dict[str, str]) -> Settings:
    settings = get_settings().model_copy(deep=True)
    for key, value in overrides.items():
        if key == "simplefin_enabled":
            settings.simplefin_enabled = value == "true"
        else:
            # A broken override must not silently switch to another account.
            value = decrypt(value) or ""
            setattr(
                settings,
                key,
                SecretStr(value) if isinstance(getattr(settings, key), SecretStr) else value,
            )
    if "enable_banking_private_key" in overrides:
        settings.enable_banking_private_key_file = ""
    return settings


async def resolve_settings(session: AsyncSession | None = None) -> Settings:
    if session is None:
        async with async_session_maker() as owned_session:
            return await resolve_settings(owned_session)
    return _resolve(await _overrides(session))


async def provider_status(session: AsyncSession) -> list[dict]:
    overrides = await _overrides(session)
    settings = _resolve(overrides)
    environment = get_settings()
    secret_storage_available = can_store_secrets()
    result = []
    for provider, fields in PROVIDER_FIELDS.items():
        statuses = {}
        for key in fields:
            present = field_present(settings, key)
            statuses[key] = {
                "configured": present,
                "source": "app" if key in overrides else "environment" if present else "none",
                "invalid": key in SECRET_FIELDS and key in overrides and not present,
                "environment_configured": field_present(environment, key),
            }
        result.append(
            {
                "name": provider,
                "configured": is_configured(provider, settings),
                "can_store_secrets": secret_storage_available,
                "fields": statuses,
                # Read-only: derived from the server URL, shown so it can be
                # registered with the provider.
                "redirect_uri": (
                    enable_banking_redirect_uri() if provider == "enable_banking" else None
                ),
            }
        )
    return result


async def update_provider(session: AsyncSession, provider: str, values: dict) -> dict:
    if (
        provider not in PROVIDER_FIELDS
        or not values
        or set(values) - set(PROVIDER_FIELDS[provider])
    ):
        raise ValueError("Unknown provider or credential field")
    # Validate the whole patch before writing anything. Never echo submitted input.
    for key, value in values.items():
        if value is None:
            continue
        if key == "simplefin_enabled":
            if type(value) is not bool:
                raise ValueError("SimpleFIN enabled must be a boolean")
        elif not isinstance(value, str) or not value.strip() or len(value) > 16000:
            raise ValueError("Credentials must be nonempty strings of at most 16000 characters")
    if any(key in SECRET_FIELDS and value is not None for key, value in values.items()):
        if not can_store_secrets():
            raise SecretStorageUnavailable(
                "Set a unique SECRET_KEY of at least 32 characters before saving credentials"
            )
    for key, value in values.items():
        row = await session.get(AppSetting, key)
        if value is None:
            if row is not None:
                await session.delete(row)
            continue
        stored = str(value).lower() if key == "simplefin_enabled" else encrypt(value.strip())
        if stored is None:
            raise ValueError("Credential cannot be empty")
        if row is None:
            session.add(AppSetting(key=key, value=stored))
        else:
            row.value = stored
    await session.commit()
    return next(item for item in await provider_status(session) if item["name"] == provider)


# --------------------------------------------------- a workspace's own (ADR 0100)

#: Providers a workspace may bring its own credentials for, and their fields.
WORKSPACE_PROVIDER_FIELDS: dict[str, tuple[str, ...]] = {
    "pluggy": PROVIDER_FIELDS["pluggy"],
}
#: Where a connection notes that it runs on its workspace's own credentials
#: (in `BankConnection.settings`). Without it, a connection runs on the
#: instance's: every connection made before this existed, and every one made
#: while the workspace had none.
CREDENTIALS_MARK = "provider_credentials"
OWN_CREDENTIALS = "workspace"


def workspace_credentials_enabled() -> bool:
    return get_settings().workspace_bank_credentials_enabled


def runs_on_own_credentials(connection) -> bool:
    return (connection.settings or {}).get(CREDENTIALS_MARK) == OWN_CREDENTIALS


async def _workspace_values(session: AsyncSession, workspace_id) -> dict[str, str]:
    """The workspace's stored fields, decrypted. A field that no longer
    decrypts (SECRET_KEY changed) is left out, so it reads as missing."""
    from app.models.workspace_provider_credential import WorkspaceProviderCredential

    rows = await session.execute(
        select(WorkspaceProviderCredential.key, WorkspaceProviderCredential.value).where(
            WorkspaceProviderCredential.workspace_id == workspace_id
        )
    )
    values = {}
    for key, value in rows.all():
        plain = decrypt(value)
        if plain:
            values[key] = plain
    return values


def _complete(values: dict[str, str], provider: str) -> bool:
    return all(values.get(key) for key in WORKSPACE_PROVIDER_FIELDS[provider])


def _with_provider(settings: Settings, provider: str, values: dict[str, str]) -> Settings:
    """`settings` with one provider's fields replaced as a whole: never one
    application's id with another's secret."""
    settings = settings.model_copy(deep=True)
    for key in WORKSPACE_PROVIDER_FIELDS[provider]:
        value = values.get(key, "")
        setattr(
            settings,
            key,
            SecretStr(value) if isinstance(getattr(settings, key), SecretStr) else value,
        )
    return settings


async def own_providers(session: AsyncSession, workspace_id) -> set[str]:
    """The providers the workspace has complete credentials of its own for;
    none while the switch is off."""
    if not workspace_credentials_enabled() or workspace_id is None:
        return set()
    values = await _workspace_values(session, workspace_id)
    return {provider for provider in WORKSPACE_PROVIDER_FIELDS if _complete(values, provider)}


async def resolve_for_workspace(session: AsyncSession, workspace_id) -> Settings:
    """The settings a new connection in this workspace uses: its own
    credentials for a provider it brought them for, the instance's for the
    rest."""
    settings = await resolve_settings(session)
    if not workspace_credentials_enabled() or workspace_id is None:
        return settings
    values = await _workspace_values(session, workspace_id)
    for provider in WORKSPACE_PROVIDER_FIELDS:
        if _complete(values, provider):
            settings = _with_provider(settings, provider, values)
    return settings


async def resolve_for_connection(session: AsyncSession, connection) -> Settings:
    """The settings an existing connection runs on: those it was made with.

    An item made on one Pluggy application cannot be read with another's
    keys, so a connection marked as running on its workspace's credentials
    never falls back to the instance's: with them gone (or the switch off)
    its provider reads as not configured, and the sync says so.
    """
    settings = await resolve_settings(session)
    provider = connection.provider
    if provider not in WORKSPACE_PROVIDER_FIELDS or not runs_on_own_credentials(connection):
        return settings
    values = (
        await _workspace_values(session, connection.workspace_id)
        if workspace_credentials_enabled()
        else {}
    )
    return _with_provider(settings, provider, values if _complete(values, provider) else {})


async def workspace_provider_status(session: AsyncSession, workspace_id) -> list[dict]:
    """What the workspace's owner sees: whether each provider has credentials
    of its own here, whether the instance has some, and how many connections
    run on the workspace's. Never a value."""
    from app.models.bank_connection import BankConnection

    values = await _workspace_values(session, workspace_id)
    instance = await resolve_settings(session)
    connections = (
        await session.execute(
            select(BankConnection.provider, BankConnection.settings).where(
                BankConnection.workspace_id == workspace_id
            )
        )
    ).all()
    result = []
    for provider, fields in WORKSPACE_PROVIDER_FIELDS.items():
        result.append(
            {
                "name": provider,
                "configured": _complete(values, provider),
                "fields": {key: {"configured": bool(values.get(key))} for key in fields},
                "instance_configured": is_configured(provider, instance),
                "can_store_secrets": can_store_secrets(),
                "connections": sum(
                    1
                    for name, conn_settings in connections
                    if name == provider and (conn_settings or {}).get(CREDENTIALS_MARK) == OWN_CREDENTIALS
                ),
            }
        )
    return result


async def update_workspace_provider(
    session: AsyncSession, workspace_id, provider: str, values: dict
) -> dict:
    """Save the workspace's own credentials for `provider`, every field at
    once (an id and a secret of two applications never meet)."""
    from app.models.workspace_provider_credential import WorkspaceProviderCredential

    fields = WORKSPACE_PROVIDER_FIELDS.get(provider)
    if fields is None or not isinstance(values, dict) or set(values) != set(fields):
        raise ValueError("Unknown provider or credential field")
    for value in values.values():
        if not isinstance(value, str) or not value.strip() or len(value) > 16000:
            raise ValueError("Credentials must be nonempty strings of at most 16000 characters")
    if not can_store_secrets():
        raise SecretStorageUnavailable(
            "Set a unique SECRET_KEY of at least 32 characters before saving credentials"
        )
    rows = {
        row.key: row
        for row in (
            await session.execute(
                select(WorkspaceProviderCredential).where(
                    WorkspaceProviderCredential.workspace_id == workspace_id,
                    WorkspaceProviderCredential.key.in_(fields),
                )
            )
        ).scalars()
    }
    for key, value in values.items():
        stored = encrypt(value.strip())
        if stored is None:
            raise ValueError("Credential cannot be empty")
        row = rows.get(key)
        if row is None:
            session.add(WorkspaceProviderCredential(workspace_id=workspace_id, key=key, value=stored))
        else:
            row.value = stored
    await session.commit()
    return next(item for item in await workspace_provider_status(session, workspace_id) if item["name"] == provider)


async def clear_workspace_provider(session: AsyncSession, workspace_id, provider: str) -> None:
    """Forget the workspace's own credentials for `provider`. Connections made
    on them stop syncing until they are saved again; new connections use the
    instance's."""
    from sqlalchemy import delete

    from app.models.workspace_provider_credential import WorkspaceProviderCredential

    fields = WORKSPACE_PROVIDER_FIELDS.get(provider)
    if fields is None:
        raise ValueError("Unknown provider")
    await session.execute(
        delete(WorkspaceProviderCredential).where(
            WorkspaceProviderCredential.workspace_id == workspace_id,
            WorkspaceProviderCredential.key.in_(fields),
        )
    )
    await session.commit()
