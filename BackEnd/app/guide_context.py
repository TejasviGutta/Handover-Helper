"""Collect and redact the selected handover's guide evidence."""
from dataclasses import dataclass, field
from typing import Any, Iterator

from app.files.redact import redact_sensitive_text
from app.gaps.service import TABLE as GAPS_TABLE

DATA_LIMIT = 500_000
DOCUMENT_STATUSES = {"redacted", "in_review", "approved"}


class GuideUnavailable(Exception):
    """A user-facing failure with no private evidence in its message."""


@dataclass
class GuideContext:
    project: str
    documents: list[tuple[str, str]] = field(default_factory=list)
    planning_records: list[tuple[str, str]] = field(default_factory=list)
    facts: dict[str, list[str]] = field(default_factory=dict)
    references: list[str] = field(default_factory=list)


def scoped_rows(db: Any, table: str, columns: str, handover_id: str) -> Iterator[dict]:
    page_size = 20
    for offset in range(0, DATA_LIMIT, page_size):
        rows = (
            db.table(table).select(columns).eq("handover_id", handover_id)
            .order("id").range(offset, offset + page_size - 1).execute().data
        )
        yield from rows
        if len(rows) < page_size:
            return
    raise GuideUnavailable("This handover exceeds the supported guide size.")


def collect_context(db: Any, handover_id: str, progress) -> GuideContext:
    rows = (
        db.table("handovers").select("project_name,status,created_at")
        .eq("id", handover_id).limit(1).execute().data
    )
    if not rows:
        raise GuideUnavailable("This handover is no longer available.")

    size = 0

    def clean(value: object) -> str:
        nonlocal size
        text = str(value or "").strip()
        size += len(text.encode("utf-8"))
        if size > DATA_LIMIT:
            raise GuideUnavailable("This handover exceeds the supported guide size.")
        return redact_sensitive_text(text).strip() if text else ""

    row = rows[0]
    context = GuideContext(clean(row.get("project_name")) or "Untitled handover")
    metadata = []
    if status := clean(row.get("status")):
        metadata.append(f"Recorded handover status: {status}")
    if created := row.get("created_at"):
        metadata.append(f"Handover created: {clean(str(created)[:10])}")
    context.facts["Project overview"] = metadata
    progress(25, "Collecting documents and redacting evidence")

    for index, document in enumerate(scoped_rows(
        db, "documents", "id,original_name,status,redacted_text", handover_id
    ), start=1):
        name = clean(document.get("original_name")) or "Untitled document"
        reference = f"D{index}"
        text = clean(document.get("redacted_text")) if document["status"] in DOCUMENT_STATUSES else ""
        context.references.append(f"[{reference}] Document: {name}" + (
            "" if text else " (no usable redacted text)"
        ))
        if text:
            context.documents.append((reference, text))

    progress(40, "Collecting knowledge gaps, decisions, contacts and tasks")
    decisions = []
    for index, decision in enumerate(scoped_rows(
        db, "decisions", "id,title,decision_date,details", handover_id
    ), start=1):
        title = clean(decision["title"]) or "Untitled decision"
        date = clean(decision["decision_date"])
        details = clean(decision.get("details")) or "Rationale and implications: Not documented"
        reference = f"DEC{index}"
        context.references.append(f"[{reference}] Decision: {title} ({date})")
        decisions.append(f"{title} ({date}) [{reference}]\n{details}")
        context.planning_records.append((reference, f"Decision: {title}\n{details}"))

    resolved, outstanding = [], []
    for index, gap in enumerate(scoped_rows(
        db, GAPS_TABLE, "id,question,answer,status", handover_id
    ), start=1):
        if gap["status"] not in {"open", "answered"}:
            continue
        question = clean(gap["question"]) or "Not documented"
        reference = f"GAP{index}"
        context.references.append(f"[{reference}] Knowledge gap ({gap['status']}): {question}")
        if gap["status"] == "answered":
            answer = clean(gap.get("answer")) or "Not documented"
            resolved.append(f"Question: {question} [{reference}]\nHuman-provided answer: {answer}")
        else:
            outstanding.append(f"{question} [{reference}]")

    contacts = []
    for index, contact in enumerate(scoped_rows(
        db, "contacts", "id,role,responsibility", handover_id
    ), start=1):
        role = clean(contact["role"]) or "Contact"
        responsibility = clean(contact.get("responsibility")) or "Responsibilities: Not documented"
        reference = f"CONTACT{index}"
        contacts.append(f"{role}: {responsibility} [{reference}]")
        context.references.append(f"[{reference}] Contact role: {role}")
        context.planning_records.append((reference, f"Contact role: {role}. {responsibility}"))

    checklist = []
    for index, task in enumerate(scoped_rows(
        db, "handover_checklist_items", "id,title,is_done", handover_id
    ), start=1):
        state = "Completed" if task["is_done"] else "Outstanding"
        title = clean(task["title"]) or "Not documented"
        reference = f"TASK{index}"
        checklist.append(f"{state}: {title} [{reference}]")
        context.references.append(f"[{reference}] Checklist: {title}")
        if not task["is_done"]:
            context.planning_records.append((reference, f"Outstanding checklist item: {title}"))

    context.facts.update({
        "Contacts and escalation responsibilities": contacts,
        "Important decisions": decisions,
        "Resolved knowledge gaps": resolved,
        "Pending work and checklist": checklist,
        "Outstanding knowledge gaps": outstanding,
    })
    if not context.documents and not any((decisions, resolved, outstanding, contacts, checklist)):
        raise GuideUnavailable("No usable handover information is available. Add a document or record handover details first.")
    return context
