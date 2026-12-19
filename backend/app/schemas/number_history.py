import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class NumberChange(BaseModel):
    """One figure that moved between two consecutive records of a screen."""

    name: str
    before: str
    after: str


class NumberHistoryRecord(BaseModel):
    """The top figures of a screen at a moment they differed from the last ones."""

    view: str
    question: dict[str, Any] = Field(default_factory=dict)
    question_key: str
    recorded_at: datetime
    code_version: str
    data_version: str
    # Name -> exact value as text (an amount keeps its digits, a count is an integer).
    values: dict[str, str]
    # Against the record before it in the same series (same screen and question)
    # that this answer also holds; None for the oldest of each series in the answer.
    changes: Optional[list[NumberChange]] = None
    # True when a deploy happened between the two records, so the data may not be
    # the only reason a figure moved; False when the code was the same, so the
    # data moved it. None where there is no record to compare with.
    code_changed: Optional[bool] = None


class NumberHistoryResponse(BaseModel):
    workspace_id: uuid.UUID
    # A figure that moved by at least this many percent is told as a notice (0: off).
    variation_percent: int = 0
    # Newest first.
    records: list[NumberHistoryRecord]
    # Pass as `before` for the next (older) page; None when there is none.
    next_before: Optional[datetime] = None
