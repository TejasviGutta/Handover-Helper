import os
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.auth import get_current_user
from app.file_security import check_uploaded_file
from dotenv import load_dotenv
from app.supabase_client import SUPABASE_URL

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

# Create the File Security router
router = APIRouter(
    prefix="/files",
    tags=["File Security"]
)

# Private Supabase Storage bucket
BUCKET_NAME = "documents"

# Supported file types and their MIME types
MIME_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".txt": "text/plain"
}


# Existing endpoint: Check files without saving them
@router.post("/check", dependencies=[Depends(get_current_user)])
async def check_file(file: UploadFile = File(...)):

    try:
        safe_filename, contents = await check_uploaded_file(file)
    finally:
        await file.close()

    return {
        "message": "File passed initial security checks",
        "filename": safe_filename,
        "size_bytes": len(contents)
    }


# New endpoint: Validate and upload a file to Supabase
@router.post("/upload", status_code=201)
async def upload_file(
    file: UploadFile = File(...),
    current_user = Depends(get_current_user)
):

    # Backend-only storage credential
    secret_key = os.getenv("SUPABASE_SECRET_KEY")

    # Do not allow uploads until storage is configured
    if not secret_key:
        raise HTTPException(
            status_code=503,
            detail="Storage upload is not configured yet"
        )

    # Run the File Security Checks before uploading
    try:
        safe_filename, contents = await check_uploaded_file(file)
    finally:
        await file.close()

    # Determine the validated file's content type
    extension = Path(safe_filename).suffix.lower()
    content_type = MIME_TYPES[extension]

    # Each user gets a separate storage folder
    storage_path = f"{current_user.id}/{safe_filename}"

    # Supabase Storage upload endpoint
    storage_url = (
        f"{SUPABASE_URL.rstrip('/')}/storage/v1/object/"
        f"{BUCKET_NAME}/{storage_path}"
    )

    # The secret key stays on the backend
    headers = {
        "apikey": secret_key,
        "Content-Type": content_type,
        "x-upsert": "false"
    }

    try:
        # Upload only after validation succeeds
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                storage_url,
                headers=headers,
                content=contents
            )

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=502,
            detail="Unable to contact Supabase Storage"
        ) from error

    # Handle unsuccessful storage operations
    if response.status_code not in (200, 201):
        print("Storage upload failed:", response.status_code)

        raise HTTPException(
            status_code=502,
            detail="Supabase Storage rejected the upload"
        )

    # Return the saved file's information
    return {
        "message": "File uploaded successfully",
        "bucket": BUCKET_NAME,
        "path": storage_path,
        "size_bytes": len(contents)
    }
