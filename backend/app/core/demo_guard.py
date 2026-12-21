"""What a public demo's session may reach (ADR 0101).

A demo visitor holds a session token like any other, so every route would
answer it. This middleware stands in front of them: a token carrying the
demo claim reaches only the routes listed here, and everything else answers
403. The list is deny by default, so a route added later stays closed to the
demo until someone decides it belongs there.

What stays out, on purpose: bank connections and imports (outbound calls,
provider costs), backups and exports, attachments (storage), agents and
document reading (LLM costs), plugins, the account's own security
(password, 2FA, passkeys, access tokens), workspace management and
invitations, every administrative and operator route, and the market data
lookups that call Yahoo. A demo also has a ceiling on how many changes it
makes per hour, so one visitor cannot grow the database without bound.

Only mounted with DEMO_ENABLED on.
"""
from __future__ import annotations

import json
import re
import time
from typing import Optional
from uuid import uuid4

import jwt
from redis.exceptions import RedisError
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import get_settings

#: The claim that marks a session token as a demo visitor's.
DEMO_CLAIM = "demo"

_READ = frozenset({"GET", "HEAD", "OPTIONS"})
_ANY = frozenset({"GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"})

#: Checked first: a match here is refused whatever `_ALLOWED` says.
_DENIED: tuple[tuple[frozenset[str], re.Pattern[str]], ...] = tuple(
    (methods, re.compile(pattern))
    for methods, pattern in (
        # Many rows at once, and files to parse.
        (_ANY, r"^/api/transactions/import(/|$)"),
        (_ANY, r"^/api/rules/import(/|$)"),
        (_ANY, r"^/api/assets/import(/|$)"),
        (_ANY, r"^/api/assets/performance/trade-import(/|$)"),
        # Files kept in storage.
        (_ANY - _READ, r"^/api/transactions/[^/]+/attachments(/|$)"),
        # Market data: each one calls Yahoo or the Treasury.
        (_ANY, r"^/api/assets/market(/|$)"),
        (_ANY, r"^/api/assets/benchmarks(/|$)"),
        (_ANY, r"^/api/assets/refresh-prices$"),
        (_ANY, r"^/api/assets/[^/]+/refresh-price$"),
        (_ANY, r"^/api/assets/[^/]+/backfill$"),
        # Filling a holding's days from a symbol's closes calls Yahoo (ADR 0207).
        (_ANY, r"^/api/price-history(/|$)"),
        # A channel outside the app (email, push) sends messages.
        (_ANY - _READ, r"^/api/notifications/preferences(/|$)"),
    )
)

#: What a demo reaches, by method and path prefix.
_ALLOWED: tuple[tuple[frozenset[str], re.Pattern[str]], ...] = tuple(
    (methods, re.compile(pattern))
    for methods, pattern in (
        # The everyday pages: read and write.
        (_ANY, r"^/api/(accounts|transactions|categories|category-groups|payees|rules)(/|$)"),
        (_ANY, r"^/api/(budgets|goals|recurring-transactions|forecast|reports|dashboard|number-history)(/|$)"),
        (_ANY, r"^/api/(search|collections|groups|reconciliation|mortgage-payments)(/|$)"),
        (_ANY, r"^/api/(assets|asset-groups|notifications|ui|onboarding)(/|$)"),
        # The account's own preferences (language, theme): `UserManager.update`
        # refuses an address, a password or a currency for a demo account.
        (_READ | {"PATCH"}, r"^/api/users/me$"),
        (_ANY, r"^/api/auth/logout$"),
        # What the shell reads to draw itself.
        (_READ, r"^/api/(info|health|currencies|timezones|fiscal|fx-rates/status|quotas/mine)(/|$)"),
        (_READ, r"^/api/setup/status$"),
        (_READ, r"^/api/workspaces(/current)?$"),
        (_READ, r"^/api/workspaces/[^/]+/(members|stats)$"),
        (_READ, r"^/api/settings/attachments$"),
        # The instance's display settings every account reads.
        (_READ, r"^/api/admin/(date-format|number-format|default-colors|accounting-mode)$"),
        (_READ, r"^/api/auth/oidc/config$"),
        # The accounts page lists the workspace's connections (none) and the
        # providers; creating or syncing one stays closed.
        (_READ, r"^/api/connections(/providers)?$"),
    )
)


def denied(method: str, path: str) -> bool:
    """Whether this request is one a demo is refused by name (`_DENIED`)."""
    method = method.upper()
    return any(method in methods and pattern.search(path) for methods, pattern in _DENIED)


def allows(method: str, path: str) -> bool:
    """Whether a demo session may make this request."""
    method = method.upper()
    if denied(method, path):
        return False
    return any(method in methods and pattern.search(path) for methods, pattern in _ALLOWED)


def demo_subject(authorization: Optional[str]) -> Optional[str]:
    """The account id of a demo session token, or None for anything else.

    The signature is checked: a claim on a token this instance did not sign
    means nothing. A token that does not decode is left to the routes, which
    refuse it as they always did.
    """
    if not authorization:
        return None
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    settings = get_settings()
    try:
        data = jwt.decode(
            value.strip(),
            settings.secret_key.get_secret_value(),
            algorithms=["HS256"],
            audience=["fastapi-users:auth"],
        )
    except jwt.PyJWTError:
        return None
    if not data.get(DEMO_CLAIM):
        return None
    subject = data.get("sub")
    return str(subject) if subject else None


async def _over_write_ceiling(subject: str) -> bool:
    """Count one change for this demo; True once the hour's ceiling is passed."""
    limit = get_settings().demo_writes_per_hour
    if limit <= 0:
        return False
    from app.core.redis import get_redis

    key = f"demo_writes:{subject}"
    now = time.time()
    try:
        redis = await get_redis()
        pipe = redis.pipeline()
        pipe.zremrangebyscore(key, 0, now - 3600)
        pipe.zcard(key)
        pipe.zadd(key, {uuid4().hex: now})
        pipe.expire(key, 3600)
        results = await pipe.execute()
    except RedisError:
        # Nothing can be counted: refuse rather than let the demo write freely.
        return True
    return results[1] >= limit


async def _answer(send: Send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class DemoGuardMiddleware:
    """Refuse a demo session the routes outside `allows`, and writes past its ceiling."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        authorization = None
        for name, value in scope.get("headers") or ():
            if name == b"authorization":
                authorization = value.decode("latin-1")
                break
        subject = demo_subject(authorization)
        if subject is None:
            await self.app(scope, receive, send)
            return
        method = scope.get("method", "GET")
        path = scope.get("path", "")
        root = scope.get("root_path") or ""
        if root and path.startswith(root):
            path = path[len(root):]
        if not path.startswith("/api/"):
            # The SPA's own files: nothing to guard.
            await self.app(scope, receive, send)
            return
        if not allows(method, path):
            await _answer(send, 403, "This isn't available in the demo.")
            return
        if method.upper() not in _READ and await _over_write_ceiling(subject):
            await _answer(send, 429, "The demo has made too many changes this hour. Try again later.")
            return
        await self.app(scope, receive, send)
