"""Checklist of tasks for a handover.

Register in main.py:
  from .routers import checklist
  app.include_router(checklist.router)

Endpoints (all under /handovers/{handover_id}):
  GET    /checklist             list items (anyone with access to the handover)
  POST   /checklist             add an item (admin or departing employee)
  PATCH  /checklist/{item_id}   tick or untick an item (anyone with write access)
  DELETE /checklist/{item_id}   remove an item (admin or departing employee)
"""

from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StringConstraints

from ..permissions import Handover, User, matches_employee, require_write_access
from ..schemas import CurrentUser, Role
from ..supabase_client import supabase_admin

router = APIRouter(prefix="/handovers/{handover_id}", tags=["checklist"])

TABLE = "handover_checklist_items"
MAX_ITEMS = 100


class ItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class ItemToggle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_done: bool


class ChecklistItem(BaseModel):
    id: UUID
    handover_id: UUID
    title: str
    is_done: bool
    completed_by: UUID | None
    completed_at: datetime | None
    created_at: datetime


def require_checklist_editor(handover: dict, user: CurrentUser) -> None:
    """Admins and the departing employee decide what is on the list."""
    if user.role == Role.viewer or (
        user.role != Role.admin and not matches_employee(user, handover["departing_employee"])
    ):
        raise HTTPException(403, "Only the departing employee or an admin can change the checklist items")


@router.get("/checklist", response_model=list[ChecklistItem])
def list_items(handover: Handover):
    return (
        supabase_admin.table(TABLE)
        .select("*")
        .eq("handover_id", handover["id"])
        .order("created_at")
        .order("id")
        .execute()
        .data
    )


@router.post("/checklist", response_model=ChecklistItem, status_code=201)
def add_item(body: ItemInput, handover: Handover, user: User):
    require_checklist_editor(handover, user)
    existing = (
        supabase_admin.table(TABLE).select("id").eq("handover_id", handover["id"]).execute().data
    )
    if len(existing) >= MAX_ITEMS:
        raise HTTPException(422, f"A checklist can have at most {MAX_ITEMS} items")
    return (
        supabase_admin.table(TABLE)
        .insert({"handover_id": handover["id"], "title": body.title, "created_by": user.id})
        .execute()
        .data[0]
    )


@router.patch("/checklist/{item_id}", response_model=ChecklistItem)
def set_done(item_id: UUID, body: ItemToggle, handover: Handover, user: User):
    require_write_access(handover, user)
    changes = (
        {"is_done": True, "completed_by": user.id, "completed_at": datetime.now(timezone.utc).isoformat()}
        if body.is_done
        else {"is_done": False, "completed_by": None, "completed_at": None}
    )
    rows = (
        supabase_admin.table(TABLE)
        .update(changes)
        .eq("id", str(item_id))
        .eq("handover_id", handover["id"])
        .execute()
        .data
    )
    if not rows:
        raise HTTPException(404, "Checklist item not found")
    return rows[0]


@router.delete("/checklist/{item_id}", status_code=204)
def delete_item(item_id: UUID, handover: Handover, user: User):
    require_checklist_editor(handover, user)
    rows = (
        supabase_admin.table(TABLE)
        .delete()
        .eq("id", str(item_id))
        .eq("handover_id", handover["id"])
        .execute()
        .data
    )
    if not rows:
        raise HTTPException(404, "Checklist item not found")
    return Response(status_code=204)