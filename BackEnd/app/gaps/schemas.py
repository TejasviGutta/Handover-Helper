from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

GapStatus = Literal["open", "answered", "dismissed"]

QUESTION_MAX_LENGTH = 1000
ANSWER_MAX_LENGTH = 5000


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GapCreate(RequestBody):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=QUESTION_MAX_LENGTH)
    ]


class GapAnswer(RequestBody):
    answer: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=ANSWER_MAX_LENGTH)
    ]


class GapStatusUpdate(RequestBody):
    # All statuses are valid input; the router rejects transitions it doesn't allow
    # (including "answered", which is only set by saving an answer) with 409.
    status: GapStatus


class GapOut(BaseModel):
    """A gap as returned to clients. Internal columns (normalized_question,
    created_by, answered_by) are never included."""

    id: UUID
    handover_id: UUID
    question: str
    times_asked: int
    status: GapStatus
    answer: str | None
    answered_at: datetime | None
    created_at: datetime
    last_asked_at: datetime


class GapCounts(BaseModel):
    open: int
    answered: int
    dismissed: int


class GapList(BaseModel):
    gaps: list[GapOut]
    counts: GapCounts


class GapRecorded(BaseModel):
    gap: GapOut
    # False when the question already existed and times_asked was increased.
    created: bool


class GapWithProject(GapOut):
    """A gap in the cross-handover list (GET /gaps)."""

    project_name: str


class AllGapsList(BaseModel):
    gaps: list[GapWithProject]
    # Totals across every accessible handover, independent of status and limit.
    counts: GapCounts
