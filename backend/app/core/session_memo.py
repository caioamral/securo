"""What a session already read, kept for the rest of its work.

A view asks the same small tables (the FX rates, the budgets) many times, once
per month or per date it works out; each ask was a round trip to the
database. A memo keeps what was read in the session's ``info`` and forgets it
whenever the session flushes, commits or rolls back, so nothing written in the
session, or committed by another one before it began again, is answered from
an old read.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import event
from sqlalchemy.orm import Session

_KEY = "session_memo"


def memo(session: Any, name: str) -> Optional[dict]:
    """The session's memo called ``name``, or None for a stand-in session (a
    mock in a test), which then reads each time."""
    sync = getattr(session, "sync_session", session)
    if not isinstance(sync, Session):
        return None
    if not sync._is_clean():
        # Changes not yet flushed: a query would flush them first (autoflush)
        # and see them, so read from the database, whose flush forgets the memo.
        return None
    return sync.info.setdefault(_KEY, {}).setdefault(name, {})


def forget(session: Any) -> None:
    sync = getattr(session, "sync_session", session)
    if isinstance(sync, Session):
        sync.info.pop(_KEY, None)


def _forget(session, *_args) -> None:
    session.info.pop(_KEY, None)


for _event in ("after_flush", "after_commit", "after_rollback", "after_soft_rollback"):
    event.listen(Session, _event, _forget)
