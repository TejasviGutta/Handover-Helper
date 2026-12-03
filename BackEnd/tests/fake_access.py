"""Fakes for app.permissions in quiz tests.

handover_access reads handovers and members through supabase_admin, not the
router's db dependency, so tests replace those two lookups instead.
"""

from app import permissions
from app.schemas import CurrentUser, Role

DEPARTING_EMAIL = "departing@example.com"
INCOMING_EMAIL = "incoming@example.com"


def make_user(id, email=None, role=Role.employee):
  return CurrentUser(id=id, email=email, role=role, email_verified=True)


def handover(id, departing=DEPARTING_EMAIL, incoming=INCOMING_EMAIL):
  return {"id": str(id), "departing_employee": departing, "incoming_employee": incoming}


def install(monkeypatch, handovers, members=None):
  """handovers: list of handover rows. members: {(handover_id, user_id): role}."""
  rows = {str(h["id"]): h for h in handovers}
  roles = {(str(h), str(u)): r for (h, u), r in (members or {}).items()}
  monkeypatch.setattr(
    permissions, "fetch_handover", lambda hid: dict(rows[str(hid)]) if str(hid) in rows else None
  )
  monkeypatch.setattr(
    permissions, "get_member_role", lambda hid, uid: roles.get((str(hid), str(uid)))
  )
