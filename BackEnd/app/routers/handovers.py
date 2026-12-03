from typing import Annotated
from pydantic import BaseModel, ConfigDict, StringConstraints
from app.permissions import User
from app.schemas import Role

from fastapi import APIRouter, HTTPException

from app.permissions import Handover
from app.supabase_client import supabase_admin


# Router for managing employee handovers
router = APIRouter(
    prefix="/handovers",
    tags=["Handover Management"]
)


# Retrieve a specific handover
@router.get("/{handover_id}")
def get_handover(handover: Handover):

    # The existing permission system checks user access
    response = (
        supabase_admin.table("handovers")
        .select(
            "id,project_name,departing_employee,"
            "incoming_employee,status,created_at"
        )
        .eq("id", handover["id"])
        .limit(1)
        .execute()
    )

    # Return an error if the handover does not exist
    if not response.data:
        raise HTTPException(
            status_code=404,
            detail="Handover not found"
        )

    return response.data[0]



# Validate the information required to create a handover
class HandoverCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_name: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100
    )]

    departing_employee: Annotated[str, StringConstraints(
        strip_whitespace=True, max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    )]

    incoming_employee: Annotated[str, StringConstraints(
        strip_whitespace=True, max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    )]


# Create a new handover
@router.post("", status_code=201)
def create_handover(data: HandoverCreate, user: User):

    # Restrict handover creation to administrators
    if user.role != Role.admin:
        raise HTTPException(
            status_code=403,
            detail="Only admins can create handovers"
        )

    # Prepare the new handover
    new_handover = {
        "project_name": data.project_name,
        "departing_employee": data.departing_employee.lower(),
        "incoming_employee": data.incoming_employee.lower(),
        "created_by": user.id,
        "status": "draft"
    }

    # Save the handover in Supabase
    response = (
        supabase_admin.table("handovers")
        .insert(new_handover)
        .execute()
    )

    if not response.data:
        raise HTTPException(
            status_code=500,
            detail="Unable to create handover"
        )

    return response.data[0]


# Validate updated handover information
class HandoverUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_name: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100
    )]


# Update an existing draft handover
@router.patch("/{handover_id}")
def update_handover(
    data: HandoverUpdate,
    handover: Handover,
    user: User
):

    # Only administrators can update handover information
    if user.role != Role.admin:
        raise HTTPException(
            status_code=403,
            detail="Only admins can update handovers"
        )

    # Update the project name only if the handover is a draft
    response = (
        supabase_admin.table("handovers")
        .update({"project_name": data.project_name})
        .eq("id", handover["id"])
        .eq("status", "draft")
        .execute()
    )

    # Prevent changes to handovers that are no longer drafts
    if not response.data:
        raise HTTPException(
            status_code=409,
            detail="Handover is no longer editable"
        )

    return response.data[0]
