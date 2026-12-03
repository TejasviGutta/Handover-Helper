"""
Handover Helper - Main FastAPI application.

Features:
- Authentication
- User and handover routes
- File validation and upload
- PII redaction
- Supabase document storage
- Secure ChromaDB indexing
- Audit logging
- Authorized file downloads
"""

import logging
import uuid

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)

from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .routers import handovers
from .routers import admin, checklist, contacts, gaps, guide_generation, handover_workflow, members, quizzes, users

from app.files.security import (
    MAX_FILE_SIZE,
    FileRejected,
    clean_label,
    validate_file,
)

from app.files.extract import (
    ExtractionFailed,
    extract_text,
)

from app.files.redact import find_pii, redact_text
from app.documents.contacts import extract_contacts, save_extracted_contacts

from app.files.storage import save_file

from app.files.downloads import (
    LINK_LIFETIME_SECONDS,
    access_reason,
    create_download_link,
    get_document,
)
from app.files.deletion import delete_document, delete_reason

from app.audit import log_event
from app.auth import get_current_user
from app.permissions import fetch_handover, matches_employee

# Our new PII-redacted ChromaDB indexing implementation.
from app.ai.redacted_vector import index_redacted_document
from app.routers import learn


logger = logging.getLogger(__name__)

app = FastAPI(title="Handover Helper API")


# ---------------------------------------------------------
# CORS
# ---------------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------
# TEAM ROUTES
# ---------------------------------------------------------

app.include_router(users.router)
app.include_router(members.router)
app.include_router(handover_workflow.router)
app.include_router(handover_workflow.directory_router)
app.include_router(handovers.router)
app.include_router(guide_generation.router)
app.include_router(learn.router)
app.include_router(quizzes.router)
app.include_router(checklist.router)
app.include_router(contacts.router)
app.include_router(admin.router)
app.include_router(gaps.router)

# ---------------------------------------------------------
# HELPERS
# ---------------------------------------------------------

def client_ip(request: Request):
    """Return the client's IP address for audit logging."""

    return request.client.host if request.client else None


# ---------------------------------------------------------
# HEALTH CHECK
# ---------------------------------------------------------

@app.get("/health")
def health():
    return {"status": "ok"}


# ---------------------------------------------------------
# FILE VALIDATION
# ---------------------------------------------------------

# Development-only endpoint.
# Remove or protect before production deployment.
@app.post("/files/check")
async def check_file(file: UploadFile = File(...), user=Depends(get_current_user)):

    content = await file.read(MAX_FILE_SIZE + 1)

    try:
        details = validate_file(file.filename, content)

    except FileRejected as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error

    return {
        "status": "accepted",
        **details,
    }


# ---------------------------------------------------------
# REDACTED DOCUMENT PREVIEW
# ---------------------------------------------------------

# Development-only endpoint.
# Remove or protect before production deployment.
@app.post("/files/preview")
async def preview_file(file: UploadFile = File(...), user=Depends(get_current_user)):

    content = await file.read(MAX_FILE_SIZE + 1)

    try:
        details = validate_file(file.filename, content)

        text = extract_text(
            content,
            details["extension"],
        )

    except (FileRejected, ExtractionFailed) as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error

    try:
        redacted, summary = redact_text(text)

    except Exception as error:
        logger.exception("Document preview redaction failed")

        raise HTTPException(
            status_code=500,
            detail="Document preview failed.",
        ) from error

    return {
        "characters": len(redacted),
        "hidden": summary,
        "preview": redacted[:3000],
    }


# ---------------------------------------------------------
# FILE UPLOAD + PII REDACTION + CHROMADB INDEXING
# ---------------------------------------------------------

@app.post("/files/upload", status_code=201)
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    handover_id: uuid.UUID = Form(...),
    user=Depends(get_current_user),
):
    """
    Secure upload workflow:

    1. Authenticate user.
    2. Validate uploaded file.
    3. Extract text.
    4. Redact detected personal information.
    5. Store original file privately in Supabase.
    6. Store redacted text in documents.redacted_text.
    7. Index ONLY redacted text in ChromaDB.
    8. Return indexing status without document contents.
    """

    ip = client_ip(request)
    label = clean_label(file.filename)
    handover = fetch_handover(str(handover_id))
    if not handover or user.role == "viewer" or (
        user.role != "admin" and not matches_employee(user, handover.get("departing_employee"))
    ):
        # Log blocked attempts. A pile of these from one person can mean
        # someone is trying to find handovers they shouldn't see.
        # Same 404 either way, so the message doesn't reveal which handovers exist.
        log_event(
            "file.upload_rejected",
            user=user,
            target_type="handover",
            target_id=handover_id,
            target_label=label,
            details={"reason": "not_allowed_on_handover" if handover else "handover_not_found"},
            ip=ip,
        )
        raise HTTPException(404, "Handover not found.")

    # -----------------------------------------------------
    # 1. READ FILE WITH SIZE LIMIT
    # -----------------------------------------------------

    content = await file.read(MAX_FILE_SIZE + 1)

    # -----------------------------------------------------
    # 2. VALIDATE FILE
    # -----------------------------------------------------

    try:
        details = validate_file(
            file.filename,
            content,
        )

    except FileRejected as error:

        log_event(
            "file.upload_rejected",
            user=user,
            target_type="file",
            target_label=label,
            details={
                "reason": str(error),
                "size": len(content),
            },
            ip=ip,
        )

        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error

    # -----------------------------------------------------
    # 3. EXTRACT TEXT
    # -----------------------------------------------------

    try:
        text = extract_text(
            content,
            details["extension"],
        )

    except ExtractionFailed as error:

        log_event(
            "file.upload_rejected",
            user=user,
            target_type="file",
            target_label=label,
            details={
                "reason": str(error),
                "size": len(content),
            },
            ip=ip,
        )

        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error

    # -----------------------------------------------------
    # 4. REDACT PERSONAL INFORMATION
    # -----------------------------------------------------

    try:
        redacted, summary = redact_text(text)

    except Exception as error:

        logger.exception("PII redaction failed")

        log_event(
            "file.upload_failed",
            user=user,
            target_type="file",
            target_label=label,
            details={
                "stage": "redaction",
            },
            ip=ip,
        )

        raise HTTPException(
            status_code=500,
            detail="This file couldn't be processed. Please try again.",
        ) from error

    contact_candidates = []
    contacts_status = "extracted"
    try:
        contact_candidates = extract_contacts(text, person_finder=find_pii)
    except Exception:
        # Contact discovery must not prevent an otherwise successful upload.
        contacts_status = "failed"
        logger.warning("Contact extraction failed during document upload")

    # Original extracted text must never enter ChromaDB.
    del text

    # -----------------------------------------------------
    # 5. SAVE DOCUMENT TO SUPABASE
    # -----------------------------------------------------

    try:
        record = save_file(
            content,
            details,
            uploaded_by=user.id,
            handover_id=str(handover_id),
            status="redacted",
            redacted_text=redacted,
            redaction_summary=summary,
        )

    except Exception as error:

        logger.exception("Saving document failed")

        log_event(
            "file.upload_failed",
            user=user,
            target_type="file",
            target_label=label,
            details={
                "stage": "save",
            },
            ip=ip,
        )

        raise HTTPException(
            status_code=500,
            detail="Upload failed. Please try again.",
        ) from error

    # -----------------------------------------------------
    # 6. SAVE CONTACTS AND AUDIT SUCCESSFUL UPLOAD
    # -----------------------------------------------------

    contacts_added = 0
    if contacts_status != "failed":
        try:
            contacts_added = save_extracted_contacts(
                contact_candidates, str(handover_id), str(record["id"]), user.id,
            )
            contacts_status = "saved"
        except Exception:
            contacts_status = "failed"
            logger.warning("Saving extracted contacts failed for document %s", record["id"])
    del contact_candidates

    log_event(
        "file.upload",
        user=user,
        target_type="document",
        target_id=record["id"],
        target_label=record["original_name"],
        details={
            "file_type": details["extension"],
            "size": details["size"],
            "pii_hidden": summary,
            "handover_id": str(handover_id),
        },
        ip=ip,
    )

    # -----------------------------------------------------
    # 7. INDEX ONLY REDACTED TEXT IN CHROMADB
    # -----------------------------------------------------

    indexing_status = "failed"
    chunks_indexed = 0

    try:
        # The text passed here has already been through
        # the Presidio redaction step.
        #
        # DO NOT replace this with original extracted text.
        chunks_indexed = index_redacted_document(
            document_id=str(record["id"]),
            filename="Document",
            redacted_text=redacted,
        )

        indexing_status = "indexed"

        log_event(
            "file.indexed",
            user=user,
            target_type="document",
            target_id=record["id"],
            target_label=record["original_name"],
            details={
                "chunks_indexed": chunks_indexed,
                "content_type": "redacted",
            },
            ip=ip,
        )

    except Exception:

        logger.exception(
            "ChromaDB indexing failed for document %s",
            record["id"],
        )

        log_event(
            "file.index_failed",
            user=user,
            target_type="document",
            target_id=record["id"],
            target_label=record["original_name"],
            details={
                "stage": "indexing",
            },
            ip=ip,
        )

    # -----------------------------------------------------
    # 8. RETURN SAFE RESPONSE
    # -----------------------------------------------------

    # No original or redacted text should be returned.
    record.pop("redacted_text", None)

    return {
        "status": "uploaded",
        "indexing_status": indexing_status,
        "chunks_indexed": chunks_indexed,
        "contacts_status": contacts_status,
        "contacts_added": contacts_added,
        "hidden": summary,
        "document": record,
    }


# ---------------------------------------------------------
# SECURE FILE DOWNLOADS
# ---------------------------------------------------------

@app.get("/files/{document_id}/download-link")
def download_link(
    document_id: uuid.UUID,
    request: Request,
    user=Depends(get_current_user),
):
    """
    Generate a temporary link for an authorized user.

    Unlike the AI pipeline, this endpoint allows authorized
    users to download the original stored file.
    """

    ip = client_ip(request)

    # -----------------------------------------------------
    # 1. LOOK UP DOCUMENT
    # -----------------------------------------------------

    try:
        document = get_document(document_id)

        reason = (
            access_reason(user, document)
            if document
            else None
        )

    except Exception as error:

        logger.exception("Document lookup failed")

        raise HTTPException(
            status_code=500,
            detail="Something went wrong. Please try again.",
        ) from error

    # -----------------------------------------------------
    # 2. CHECK AUTHORIZATION
    # -----------------------------------------------------

    if reason is None:

        log_event(
            "file.download_denied",
            user=user,
            target_type="document",
            target_id=document_id,
            target_label=(
                document["original_name"]
                if document
                else None
            ),
            details={
                "reason": (
                    "not_allowed"
                    if document
                    else "not_found"
                ),
            },
            ip=ip,
        )

        raise HTTPException(
            status_code=404,
            detail="File not found",
        )

    # -----------------------------------------------------
    # 3. GENERATE SHORT-LIVED LINK
    # -----------------------------------------------------

    try:
        url = create_download_link(document)

    except Exception as error:

        logger.exception("Download link creation failed")

        raise HTTPException(
            status_code=500,
            detail="Something went wrong. Please try again.",
        ) from error

    # -----------------------------------------------------
    # 4. AUDIT LINK CREATION
    # -----------------------------------------------------

    log_event(
        "file.download_link_created",
        user=user,
        target_type="document",
        target_id=document["id"],
        target_label=document["original_name"],
        details={
            "access": reason,
            "expires_in_seconds": LINK_LIFETIME_SECONDS,
        },
        ip=ip,
    )

    return {
        "url": url,
        "file_name": document["original_name"],
        "expires_in_seconds": LINK_LIFETIME_SECONDS,
    }


# ---------------------------------------------------------
# DELETE A FILE
# ---------------------------------------------------------

@app.delete("/files/{document_id}", status_code=204)
def delete_file(
    document_id: uuid.UUID,
    request: Request,
    user=Depends(get_current_user),
):
    """Delete a file from the AI index, storage, and database."""

    ip = client_ip(request)

    try:
        document = get_document(document_id)
        reason = delete_reason(user, document) if document else None
    except Exception as error:
        logger.exception("Document lookup failed")
        raise HTTPException(
            status_code=500,
            detail="Something went wrong. Please try again.",
        ) from error

    if reason is None:
        log_event(
            "file.delete_denied",
            user=user,
            target_type="document",
            target_id=document_id,
            target_label=document["original_name"] if document else None,
            details={"reason": "not_allowed" if document else "not_found"},
            ip=ip,
        )
        raise HTTPException(status_code=404, detail="File not found")

    try:
        delete_document(document)
    except Exception as error:
        logger.exception("File deletion failed for document %s", document_id)
        log_event(
            "file.delete_failed",
            user=user,
            target_type="document",
            target_id=document_id,
            target_label=document["original_name"],
            ip=ip,
        )
        raise HTTPException(
            status_code=500,
            detail="Could not delete the file. Please try again.",
        ) from error

    log_event(
        "file.delete",
        user=user,
        target_type="document",
        target_id=document_id,
        target_label=document["original_name"],
        details={
            "access": reason,
            "handover_id": str(document["handover_id"]) if document.get("handover_id") else None,
        },
        ip=ip,
    )

    return Response(status_code=204)