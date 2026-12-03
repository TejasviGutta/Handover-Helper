"""Tests for the handover checklist."""

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.routers import checklist
from app.schemas import Role
from tests import fake_access
from tests.fake_access import DEPARTING_EMAIL, INCOMING_EMAIL, make_user

HANDOVER = "00000000-0000-0000-0000-0000000000aa"
OTHER = "00000000-0000-0000-0000-0000000000ab"
ITEM = "00000000-0000-0000-0000-0000000000d1"


class ChecklistQuery:
  """Just enough of the Supabase query builder for the checklist routes."""

  def __init__(self, rows):
    self.all = rows
    self.filters = []
    self.action = "select"
    self.payload = None

  def select(self, *_):
    return self

  def eq(self, column, value):
    self.filters.append((column, str(value)))
    return self

  def order(self, column, desc=False):
    return self

  def insert(self, row):
    self.action, self.payload = "insert", dict(row)
    return self

  def update(self, changes):
    self.action, self.payload = "update", dict(changes)
    return self

  def delete(self):
    self.action = "delete"
    return self

  def _matching(self):
    return [r for r in self.all if all(str(r.get(c)) == v for c, v in self.filters)]

  def execute(self):
    if self.action == "insert":
      row = {
        "id": str(uuid.uuid4()), "is_done": False, "completed_by": None, "completed_at": None,
        "created_at": datetime.now(timezone.utc).isoformat(), **self.payload,
      }
      self.all.append(row)
      return SimpleNamespace(data=[dict(row)])
    rows = self._matching()
    if self.action == "update":
      for row in rows:
        row.update(self.payload)
    elif self.action == "delete":
      for row in rows:
        self.all.remove(row)
    return SimpleNamespace(data=[dict(r) for r in rows])


class ChecklistDB:
  def __init__(self, items):
    self.items = items

  def table(self, name):
    assert name == "handover_checklist_items"
    return ChecklistQuery(self.items)


def item(id=ITEM, handover=HANDOVER, title="Share drive access", done=False):
  return {
    "id": id, "handover_id": handover, "title": title, "is_done": done,
    "completed_by": None, "completed_at": None,
    "created_at": datetime.now(timezone.utc).isoformat(),
  }


@pytest.fixture(autouse=True)
def access(monkeypatch):
  fake_access.install(
    monkeypatch,
    [fake_access.handover(HANDOVER), fake_access.handover(OTHER, "x@example.com", "y@example.com")],
    members={(HANDOVER, "member_viewer"): "viewer"},
  )


@pytest.fixture
def db(monkeypatch):
  database = ChecklistDB([item(), item(id="00000000-0000-0000-0000-0000000000d2", handover=OTHER)])
  monkeypatch.setattr(checklist, "supabase_admin", database)
  return database


def make_client(user):
  app = FastAPI()
  app.include_router(checklist.router)
  app.dependency_overrides[get_current_user] = lambda: user
  return TestClient(app)


DEPARTING = make_user("user_dep", DEPARTING_EMAIL)
INCOMING = make_user("11111111-1111-1111-1111-111111111111", INCOMING_EMAIL)
ADMIN = make_user("admin_1", "admin@example.com", role=Role.admin)
OUTSIDER = make_user("outsider", "outsider@example.com")
MEMBER_VIEWER = make_user("member_viewer", "mv@example.com")
VIEWER = make_user("viewer_1", INCOMING_EMAIL, role=Role.viewer)

BASE = f"/handovers/{HANDOVER}/checklist"


# ---------- list ----------

def test_list_shows_only_this_handovers_items(db):
  res = make_client(INCOMING).get(BASE)
  assert res.status_code == 200
  assert [row["id"] for row in res.json()] == [ITEM]


def test_list_requires_handover_access(db):
  assert make_client(OUTSIDER).get(BASE).status_code == 404


# ---------- add ----------

def test_departing_employee_can_add_item(db):
  res = make_client(DEPARTING).post(BASE, json={"title": "  Introduce the client  "})
  assert res.status_code == 201
  assert res.json()["title"] == "Introduce the client" and res.json()["is_done"] is False
  assert db.items[-1]["created_by"] == DEPARTING.id


def test_admin_can_add_item(db):
  assert make_client(ADMIN).post(BASE, json={"title": "Hand over the vault"}).status_code == 201


def test_incoming_employee_cannot_add_item(db):
  assert make_client(INCOMING).post(BASE, json={"title": "Sneaky"}).status_code == 403


def test_add_rejects_empty_or_extra_fields(db):
  client = make_client(DEPARTING)
  assert client.post(BASE, json={"title": "   "}).status_code == 422
  assert client.post(BASE, json={"title": "ok", "is_done": True}).status_code == 422


def test_add_stops_at_the_item_limit(db, monkeypatch):
  monkeypatch.setattr(checklist, "MAX_ITEMS", 1)
  assert make_client(DEPARTING).post(BASE, json={"title": "One too many"}).status_code == 422


# ---------- tick ----------

def test_incoming_employee_can_tick_and_untick(db):
  client = make_client(INCOMING)
  res = client.patch(f"{BASE}/{ITEM}", json={"is_done": True})
  assert res.status_code == 200
  body = res.json()
  assert body["is_done"] is True and body["completed_by"] == INCOMING.id and body["completed_at"]
  res = client.patch(f"{BASE}/{ITEM}", json={"is_done": False})
  assert res.json()["is_done"] is False and res.json()["completed_by"] is None


def test_read_only_people_cannot_tick(db):
  for user in (VIEWER, MEMBER_VIEWER):
    assert make_client(user).patch(f"{BASE}/{ITEM}", json={"is_done": True}).status_code == 403
  assert db.items[0]["is_done"] is False


def test_tick_cannot_reach_another_handovers_item(db):
  other_item = "00000000-0000-0000-0000-0000000000d2"
  assert make_client(INCOMING).patch(f"{BASE}/{other_item}", json={"is_done": True}).status_code == 404


def test_tick_unknown_item_is_404(db):
  missing = "00000000-0000-0000-0000-0000000000ff"
  assert make_client(INCOMING).patch(f"{BASE}/{missing}", json={"is_done": True}).status_code == 404


# ---------- delete ----------

def test_departing_employee_can_delete_item(db):
  assert make_client(DEPARTING).delete(f"{BASE}/{ITEM}").status_code == 204
  assert all(row["id"] != ITEM for row in db.items)


def test_incoming_employee_cannot_delete_item(db):
  assert make_client(INCOMING).delete(f"{BASE}/{ITEM}").status_code == 403
  assert any(row["id"] == ITEM for row in db.items)


def test_delete_cannot_reach_another_handovers_item(db):
  other_item = "00000000-0000-0000-0000-0000000000d2"
  assert make_client(DEPARTING).delete(f"{BASE}/{other_item}").status_code == 404
  assert any(row["id"] == other_item for row in db.items)