from app.files.downloads import FULL_ACCESS_ROLES, get_role
from app.files.storage import BUCKET, get_client
from app.permissions import fetch_handover, matches_employee


def delete_reason(user, document):
    """Returns why this user may delete this file, or None if they may not.

    Allowed: admins, the person who uploaded it, and the departing employee
    on the file's handover. Viewers can never delete.
    """
    role = getattr(user, "role", None) or get_role(user)
    role = getattr(role, "value", role)

    if role == "viewer":
        return None
    if role in FULL_ACCESS_ROLES:
        return f"role:{role}"
    if document.get("uploaded_by") and str(document["uploaded_by"]) == str(user.id):
        return "uploader"

    handover_id = document.get("handover_id")
    handover = fetch_handover(str(handover_id)) if handover_id else None
    if handover and matches_employee(user, handover.get("departing_employee")):
        return "departing_employee"
    return None


def delete_document(document):
    """Removes the file's AI chunks, the stored file, then its database row."""
    # Imported here so this file loads fast and tests don't need the AI libraries.
    from app.ai.redacted_vector import collection

    document_id = str(document["id"])
    client = get_client()

    # 1. AI index: stops the AI from answering using this file.
    collection.delete(where={"document_id": document_id})

    # 2. The stored file. Removing a file that is already gone is not an error.
    if document.get("storage_path"):
        client.storage.from_(BUCKET).remove([document["storage_path"]])

    # 3. The database row. Learn chats about this file are removed with it.
    client.table("documents").delete().eq("id", document_id).execute()