from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ..permissions import Handover, User, require_write_access
from ..supabase_client import supabase_admin

router = APIRouter(prefix="/handovers/{handover_id}/contacts", tags=["contacts"])


class ContactInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    email: Annotated[str, StringConstraints(
        strip_whitespace=True, max_length=254, pattern=r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$"
    )]
    role: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    responsibility: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""


class ContactUpdate(ContactInput):
    revision: int = Field(ge=1)


class Contact(ContactInput):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    handover_id: UUID
    revision: int
    created_by: UUID
    created_at: datetime
    source_document_id: UUID | None = None


@router.get("", response_model=list[Contact])
def list_contacts(
    handover: Handover,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
):
    return (
        supabase_admin.table("contacts").select("*")
        .eq("handover_id", handover["id"]).order("name").order("id")
        .range(offset, offset + limit - 1).execute().data
    )


@router.post("", response_model=Contact, status_code=201)
def create_contact(body: ContactInput, handover: Handover, user: User):
    require_write_access(handover, user)
    return supabase_admin.table("contacts").insert({
        **body.model_dump(), "handover_id": handover["id"], "created_by": user.id,
    }).execute().data[0]


@router.put("/{contact_id}", response_model=Contact)
def update_contact(contact_id: UUID, body: ContactUpdate, handover: Handover, user: User):
    require_write_access(handover, user)
    rows = (
        supabase_admin.table("contacts")
        .update({**body.model_dump(exclude={"revision"}), "revision": body.revision + 1})
        .eq("handover_id", handover["id"]).eq("id", str(contact_id))
        .eq("revision", body.revision).execute().data
    )
    if not rows:
        raise HTTPException(409, "Contact changed or was removed. Reload contacts and try again.")
    return rows[0]


@router.delete("/{contact_id}", status_code=204)
def delete_contact(
    contact_id: UUID, handover: Handover, user: User,
    revision: Annotated[int, Query(ge=1)],
):
    require_write_access(handover, user)
    rows = (
        supabase_admin.table("contacts").delete()
        .eq("handover_id", handover["id"]).eq("id", str(contact_id))
        .eq("revision", revision).execute().data
    )
    if not rows:
        raise HTTPException(409, "Contact changed or was removed. Reload contacts and try again.")
    return Response(status_code=204)
