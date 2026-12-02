"""Knowledge gap logic shared by the gaps API and, later, the Learn chatbot.

Functions take the Supabase client as `db` so callers (and tests) choose it.
Never log question or answer text here.
"""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from postgrest.exceptions import APIError

from app.gaps.schemas import QUESTION_MAX_LENGTH
from app.permissions import matches_employee
from app.schemas import CurrentUser, Role

TABLE = "knowledge_gaps"
# Columns safe to return to clients.
PUBLIC_FIELDS = (
    "id",
    "handover_id",
    "question",
    "times_asked",
    "status",
    "answer",
    "answered_at",
    "created_at",
    "last_asked_at",
)
PUBLIC_COLUMNS = ",".join(PUBLIC_FIELDS)
UNIQUE_VIOLATION = "23505"
MAX_ATTEMPTS = 5


class GapRecordError(RuntimeError):
    """The gap could not be recorded because of repeated concurrent updates."""


def clean_question(question: str) -> str:
    """Trim and collapse runs of whitespace into single spaces."""
    return " ".join(str(question).split())


def normalize_question(question: str) -> str:
    """Key used to merge duplicates: lowercase, trimmed, single spaces."""
    return clean_question(question).lower()


def public_gap(row: dict) -> dict:
    return {field: row.get(field) for field in PUBLIC_FIELDS}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def can_edit_gaps(handover: dict, user: CurrentUser) -> bool:
    """Who may answer, dismiss or reopen gaps.

    NOTE: mirrors the `can_edit` flag computed in list_workflow_handovers
    (app/routers/handover_workflow.py): not an app-level viewer, and either an
    admin or the handover's departing employee. Replace this with the shared
    helper if that logic moves into app/permissions.py.
    """
    can_write = user.role != Role.viewer
    admin = user.role == Role.admin
    departing = matches_employee(user, handover.get("departing_employee"))
    return can_write and (admin or departing)


def _find(db: Any, handover_id: str, normalized: str) -> dict | None:
    rows = (
        db.table(TABLE)
        .select(f"{PUBLIC_COLUMNS},normalized_question")
        .eq("handover_id", handover_id)
        .eq("normalized_question", normalized)
        .limit(1)
        .execute()
        .data
    )
    return rows[0] if rows else None


def record_gap(
    db: Any, handover_id: UUID | str, question: str, user_id: str | None
) -> tuple[dict, bool]:
    """Add a question to a handover's gaps, or count it again if it already exists.

    Returns (gap, created). Safe under concurrent calls:
      - two first inserts of the same question: the unique constraint
        (handover_id, normalized_question) rejects one, which then counts it again;
      - concurrent increments: compare-and-set on times_asked, retried, so no
        count is lost.
    A dismissed gap stays dismissed when asked again.
    """
    text = clean_question(question)
    if not text or len(text) > QUESTION_MAX_LENGTH:
        raise ValueError(f"question must be 1-{QUESTION_MAX_LENGTH} characters")
    normalized = text.lower()
    handover_key = str(handover_id)

    for _ in range(MAX_ATTEMPTS):
        existing = _find(db, handover_key, normalized)
        if existing is None:
            try:
                rows = (
                    db.table(TABLE)
                    .insert({
                        "handover_id": handover_key,
                        "question": text,
                        "normalized_question": normalized,
                        "created_by": user_id,
                    })
                    .execute()
                    .data
                )
                return public_gap(rows[0]), True
            except APIError as error:
                if error.code != UNIQUE_VIOLATION:
                    raise
                # Another request inserted it first; count it on the next pass.
                continue

        count = existing["times_asked"]
        rows = (
            db.table(TABLE)
            .update({"times_asked": count + 1, "last_asked_at": now_iso()})
            .eq("id", existing["id"])
            .eq("times_asked", count)
            .execute()
            .data
        )
        if rows:
            return public_gap(rows[0]), False
        # times_asked changed underneath us; read it again and retry.

    raise GapRecordError("gap could not be recorded")
