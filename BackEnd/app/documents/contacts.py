"""Extract contact fields locally, without sending document text to an LLM."""

import csv
import re

from app.supabase_client import supabase_admin

EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,}")
LABELS = {
    "name": {"name", "contact", "contact name", "full name"},
    "email": {"email", "email address", "e-mail"},
    "role": {"role", "team", "title", "role or team", "department"},
    "responsibility": {"responsibility", "responsibilities", "contact them about", "contact for", "handles"},
}


def field_name(value: str) -> str | None:
    normalized = value.strip().lower().rstrip(":")
    return next((field for field, labels in LABELS.items() if normalized in labels), None)


def table_contacts(lines: list[str]) -> list[dict]:
    contacts = []
    headers = None
    delimiter = None
    for line in lines:
        if not line.strip():
            headers = None
            continue
        candidate_delimiter = next((char for char in ("|", "\t", ",", ";") if char in line), None)
        if not candidate_delimiter:
            headers = None
            continue
        cells = next(csv.reader([line.strip().strip("|")], delimiter=candidate_delimiter))
        fields = [field_name(cell) for cell in cells]
        if "email" in fields:
            headers, delimiter = fields, candidate_delimiter
            continue
        if headers and candidate_delimiter == delimiter and len(cells) == len(headers):
            values = {key: value.strip() for key, value in zip(headers, cells) if key}
            if EMAIL.fullmatch(values.get("email", "")):
                contacts.append(values)
    return contacts


def extract_contacts(text: str, person_finder=None) -> list[dict]:
    """Prefer table/label evidence. Missing names use the email as a label.

    person_finder optionally supplies local Presidio PERSON spans. It never
    supplies roles or responsibilities, which require explicit document fields.
    """
    candidates = table_contacts(text.splitlines())
    for block in re.split(r"\n\s*\n", text):
        labeled = {}
        for line in block.splitlines():
            label, separator, value = line.partition(":")
            key = field_name(label)
            if separator and key:
                labeled[key] = value.strip()
        matches = list(EMAIL.finditer(block))
        if not matches:
            continue
        # Very large unbroken paragraphs can exceed the local NLP model limit.
        # Email and table extraction remain available without name inference.
        people = person_finder(block) if person_finder and len(block) <= 100_000 else []
        for match in matches:
            line_start = block.rfind("\n", 0, match.start()) + 1
            line_end = block.find("\n", match.end())
            if line_end == -1:
                line_end = len(block)
            nearby = [
                person for person in people
                if person.entity_type == "PERSON"
                and person.start >= line_start and person.end <= line_end
            ]
            if len(matches) == 1 and not nearby:
                nearby = [person for person in people if person.entity_type == "PERSON"]
            name = block[nearby[0].start:nearby[0].end] if len(nearby) == 1 else ""
            # Label fields apply only when the block identifies a single contact.
            values = labeled if len(matches) == 1 else {}
            candidates.append({
                "email": match.group(),
                "name": values.get("name") or name or match.group(),
                "role": values.get("role") or "Contact",
                "responsibility": values.get("responsibility", ""),
            })
    unique = {}
    for candidate in candidates:
        email = candidate["email"].strip().lower()
        if len(email) > 254:
            continue
        # Structured rows precede text fallbacks, preserving their richer fields.
        unique.setdefault(email, {
            "email": email,
            "name": (candidate.get("name") or email)[:200],
            "role": (candidate.get("role") or "Contact")[:200],
            "responsibility": candidate.get("responsibility", "")[:2000],
        })
    return list(unique.values())


def save_extracted_contacts(candidates: list[dict], handover_id: str, document_id: str, user_id: str) -> int:
    if not candidates:
        return 0
    existing = set()
    offset = 0
    while True:
        rows = (
            supabase_admin.table("contacts").select("email")
            .eq("handover_id", handover_id).order("id")
            .range(offset, offset + 199).execute().data
        )
        existing.update(row["email"].strip().lower() for row in rows)
        if len(rows) < 200:
            break
        offset += 200
    entries = [{
        **candidate,
        "handover_id": handover_id,
        "created_by": user_id,
        "source_document_id": document_id,
        "extraction_key": candidate["email"].strip().lower(),
    } for candidate in candidates if candidate["email"].strip().lower() not in existing]
    if not entries:
        return 0
    return len(supabase_admin.table("contacts").upsert(
        entries, on_conflict="handover_id,extraction_key", ignore_duplicates=True,
    ).execute().data)
