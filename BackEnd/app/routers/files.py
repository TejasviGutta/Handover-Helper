import os
from pathlib import Path

import re
from fastapi import Response
from supabase import create_client
from storage3.exceptions import StorageApiError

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

    return {
        "message": "File uploaded successfully",
        "bucket": BUCKET_NAME,
        "path": storage_path,
        "size_bytes": len(contents)
    }


@router.get("/download/{filename}")
def download_file(
    filename: str,
    current_user = Depends(get_current_user)
):
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}", filename)
        or ".." in filename
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid filename"
        )
    extension = Path(filename).suffix.lower()
    if extension not in MIME_TYPES:
        raise HTTPException(
            status_code=415,
            detail="Unsupported file type"
        )
    secret_key = os.getenv("SUPABASE_SECRET_KEY")

    if not secret_key:
        raise HTTPException(
            status_code=503,
            detail="Storage download is not configured"
        )

    storage_path = f"{current_user.id}/{filename}"
    try:
        db = create_client(SUPABASE_URL, secret_key)
        contents = (
            db.storage
            .from_(BUCKET_NAME)
            .download(storage_path)
        )
    except StorageApiError as error:
        
        if (
             getattr(error, "status_code", None) == 404
             or getattr(error, "code", None) in ("NoSuchKey", "not_found")
        ):
            raise HTTPException(
                status_code=404,
                detail="File not found"
            ) from error
        
        print("Storage download error:", type(error).__name__)
        raise HTTPException(
            status_code=502,
            detail="Unable to download file"
        ) from error

    except Exception as error:
        print("Download error:", type(error).__name__)
        raise HTTPException(
            status_code=502,
            detail="Unable to download file"
        ) from error

    return Response(
        content=contents,
        media_type=MIME_TYPES[extension],
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control" : "private, no-store"
            }
    )