"""A workspace's own bank provider credentials (ADR 0109).

Mounted only with `WORKSPACE_BANK_CREDENTIALS=true` (never on a managed
instance). The workspace's owner gives it its own Pluggy application: new
connections here are made on it, counted on its holder's Pluggy plan instead
of the instance's. No route ever returns a value; access tokens never reach
them (not mapped in `access_token_scopes`).
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace, current_writable_workspace
from app.schemas.workspace_bank_credentials import WorkspaceBankCredentialRead
from app.services import provider_settings

router = APIRouter(prefix="/api/workspace-bank-credentials", tags=["workspace-bank-credentials"])


@router.get("", response_model=list[WorkspaceBankCredentialRead])
async def list_credentials(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    ctx.require_owner()
    return await provider_settings.workspace_provider_status(session, ctx.workspace.id)


@router.put("/{provider}", response_model=WorkspaceBankCredentialRead)
async def save_credentials(
    provider: str,
    request: Request,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    ctx.require_owner()
    # Parsed by hand so a validation error can never echo a submitted secret.
    try:
        body = await request.json()
        if not isinstance(body, dict) or set(body) != {"values"} or not isinstance(body["values"], dict):
            raise ValueError("Invalid credentials")
        return await provider_settings.update_workspace_provider(
            session, ctx.workspace.id, provider, body["values"]
        )
    except provider_settings.SecretStorageUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid credentials") from None


@router.delete("/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def clear_credentials(
    provider: str,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    ctx.require_owner()
    try:
        await provider_settings.clear_workspace_provider(session, ctx.workspace.id, provider)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown provider") from None
