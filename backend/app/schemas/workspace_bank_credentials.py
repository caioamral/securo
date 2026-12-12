"""A workspace's own bank provider credentials (ADR 0100): status only, never
a value."""
from pydantic import BaseModel


class WorkspaceCredentialFieldStatus(BaseModel):
    configured: bool


class WorkspaceBankCredentialRead(BaseModel):
    name: str
    #: The workspace has every field of its own: new connections use them.
    configured: bool
    fields: dict[str, WorkspaceCredentialFieldStatus]
    #: The instance has credentials for this provider, used without the workspace's.
    instance_configured: bool
    can_store_secrets: bool
    #: Connections of this workspace that run on its own credentials.
    connections: int
