"""HTTP endpoints for knowledge gaps ("Close the gaps" step).

  GET   /handovers/{handover_id}/gaps   list gaps + counts      handover_access
  POST  /handovers/{handover_id}/gaps   add or count a question handover_access + require_write_access
  PUT   /gaps/{gap_id}/answer           save or edit an answer  handover_access + can_edit_gaps
  PATCH /gaps/{gap_id}/status           dismiss or reopen       handover_access + can_edit_gaps

No access: 404. Access but no permission: 403. Question and answer text is never logged.
"""

import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.gaps.schemas import (
    GapAnswer,
    GapCreate,
    GapList,
    GapOut,
    GapRecorded,
    GapStatusUpdate,
)
from app.gaps.service import (
    PUBLIC_COLUMNS,
    TABLE,
    GapRecordError,
    can_edit_gaps,
    now_iso,
    public_gap,
    record_gap,
)
from app.permissions import Handover, User, handover_access, require_write_access
from app.schemas import CurrentUser

logger = logging.getLogger(__name__)

router = APIRouter(tags=["knowledge gaps"])

PAGE_SIZE = 500
# PATCH /status only allows these (current, requested) transitions.
ALLOWED_TRANSITIONS = {("open", "dismissed"), ("dismissed", "open")}


def get_db() -> Any:
    # Imported lazily so tests can override this without real credentials.
    from app.supabase_client import supabase_admin

    return supabase_admin


def _gap_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, detail="Gap not found.")


def _load_editable_gap(db: Any, gap_id: UUID, user: CurrentUser) -> dict:
    """Return the gap if the user may answer, dismiss or reopen it."""
    rows = (
        db.table(TABLE).select("id,handover_id,status").eq("id", str(gap_id)).limit(1).execute().data
    )
    if not rows:
        raise _gap_not_found()
    gap = rows[0]
    try:
        handover = handover_access(UUID(str(gap["handover_id"])), user)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise _gap_not_found()
        raise
    if not can_edit_gaps(handover, user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="Only the departing employee or an admin can answer gaps.",
        )
    return gap


@router.get("/handovers/{handover_id}/gaps", response_model=GapList)
def list_gaps(handover: Handover, db: Any = Depends(get_db)) -> GapList:
    gaps: list[dict] = []
    offset = 0
    while True:
        rows = (
            db.table(TABLE)
            .select(PUBLIC_COLUMNS)
            .eq("handover_id", handover["id"])
            .order("times_asked", desc=True)
            .order("last_asked_at", desc=True)
            .order("id")
            .range(offset, offset + PAGE_SIZE - 1)
            .execute()
            .data
        )
        gaps.extend(public_gap(row) for row in rows)
        if len(rows) < PAGE_SIZE:
            break
        offset += PAGE_SIZE

    counts = {"open": 0, "answered": 0, "dismissed": 0}
    for gap in gaps:
        counts[gap["status"]] += 1
    return GapList(gaps=gaps, counts=counts)


@router.post("/handovers/{handover_id}/gaps", response_model=GapRecorded)
def add_gap(
    body: GapCreate,
    handover: Handover,
    user: User,
    response: Response,
    db: Any = Depends(get_db),
) -> GapRecorded:
    require_write_access(handover, user)
    try:
        gap, created = record_gap(db, handover["id"], body.question, user.id)
    except GapRecordError:
        logger.warning("gap record gave up after concurrent updates")
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The gap could not be saved right now. Please try again.",
        )
    except Exception as exc:
        # Log the type only; messages may contain the question text.
        logger.error("gap record failed: %s", type(exc).__name__)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The gap could not be saved. Please try again.",
        )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    logger.info("gap recorded: created=%s times_asked=%d", created, gap["times_asked"])
    return GapRecorded(gap=gap, created=created)


@router.put("/gaps/{gap_id}/answer", response_model=GapOut)
def answer_gap(
    gap_id: UUID,
    body: GapAnswer,
    user: User,
    db: Any = Depends(get_db),
) -> GapOut:
    _load_editable_gap(db, gap_id, user)
    try:
        rows = (
            db.table(TABLE)
            .update({
                "answer": body.answer,
                "status": "answered",
                "answered_by": user.id,
                "answered_at": now_iso(),
            })
            .eq("id", str(gap_id))
            .execute()
            .data
        )
    except Exception as exc:
        logger.error("gap answer failed: %s", type(exc).__name__)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The answer could not be saved. Please try again.",
        )
    if not rows:
        raise _gap_not_found()
    logger.info("gap answered")
    return public_gap(rows[0])


@router.patch("/gaps/{gap_id}/status", response_model=GapOut)
def update_gap_status(
    gap_id: UUID,
    body: GapStatusUpdate,
    user: User,
    db: Any = Depends(get_db),
) -> GapOut:
    gap = _load_editable_gap(db, gap_id, user)
    current = gap["status"]
    if (current, body.status) not in ALLOWED_TRANSITIONS:
        detail = (
            "Save an answer to mark a gap answered."
            if body.status == "answered"
            else f"A gap that is {current} can't be changed to {body.status}."
        )
        raise HTTPException(status.HTTP_409_CONFLICT, detail=detail)

    # Only update if the status is still what we checked, so concurrent changes
    # are rejected instead of overwritten.
    rows = (
        db.table(TABLE)
        .update({"status": body.status})
        .eq("id", str(gap_id))
        .eq("status", current)
        .execute()
        .data
    )
    if not rows:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="This gap was changed. Reload and try again."
        )
    logger.info("gap status changed: %s -> %s", current, body.status)
    return public_gap(rows[0])
