"""Read-only data for the Admin page tabs.

Register in main.py:
  from .routers import admin
  app.include_router(admin.router)

Endpoints:
  GET /admin/decisions   recent decisions across the handovers the user may see
  GET /admin/reviews     handover guides waiting for review

Only admins and managers may call these. Admins see every handover; managers see
only the handovers they belong to. Everyone else gets 403.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from ..permissions import User, accessible_handover_ids
from ..schemas import Role
from ..supabase_client import supabase_admin


def require_admin_page(user: User) -> None:
    if user.role not in (Role.admin, Role.manager):
        raise HTTPException(403, "Only admins and managers can use the Admin page")


router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin_page)])


def _lookup(table: str, columns: str, ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    rows = supabase_admin.table(table).select(columns).in_("id", ids).execute().data
    return {row["id"]: row for row in rows}


def _person(people: dict[str, dict], user_id: str | None) -> str:
    profile = people.get(user_id) or {}
    return profile.get("full_name") or profile.get("email") or "Unknown"


@router.get("/decisions")
def recent_decisions(user: User, limit: Annotated[int, Query(ge=1, le=100)] = 50):
    handover_ids = accessible_handover_ids(user)
    if handover_ids is not None and not handover_ids:
        return []

    query = (
        supabase_admin.table("decisions")
        .select("id,handover_id,decision_date,title,decided_by")
        .order("decision_date", desc=True)
        .order("created_at", desc=True)
        .limit(limit)
    )
    if handover_ids is not None:
        query = query.in_("handover_id", handover_ids)
    decisions = query.execute().data

    projects = _lookup("handovers", "id,project_name", sorted({d["handover_id"] for d in decisions}))
    people = _lookup("profiles", "id,email,full_name", sorted({d["decided_by"] for d in decisions}))

    return [
        {
            "id": d["id"],
            "date": d["decision_date"],
            "title": d["title"],
            "project": (projects.get(d["handover_id"]) or {}).get("project_name") or "Untitled handover",
            "by": _person(people, d["decided_by"]),
        }
        for d in decisions
    ]


@router.get("/reviews")
def guides_in_review(user: User):
    handover_ids = accessible_handover_ids(user)
    if handover_ids is not None and not handover_ids:
        return []

    query = (
        supabase_admin.table("handover_guides")
        .select("handover_id,revision,submitted_by")
        .eq("status", "in_review")
    )
    if handover_ids is not None:
        query = query.in_("handover_id", handover_ids)
    guides = query.execute().data

    projects = _lookup("handovers", "id,project_name", sorted({g["handover_id"] for g in guides}))
    submitters = sorted({g["submitted_by"] for g in guides if g["submitted_by"]})
    people = _lookup("profiles", "id,email,full_name", submitters)

    reviews = [
        {
            "handover_id": g["handover_id"],
            "project": (projects.get(g["handover_id"]) or {}).get("project_name") or "Untitled handover",
            "by": _person(people, g["submitted_by"]),
            "submitted_by_id": g["submitted_by"],
            "revision": g["revision"],
        }
        for g in guides
    ]
    return sorted(reviews, key=lambda review: review["project"].lower())