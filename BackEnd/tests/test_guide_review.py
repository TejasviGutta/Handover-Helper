"""Tests for who may approve or reject a handover guide."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.routers import handover_workflow
from app.schemas import Role
from tests import fake_access
from tests.fake_access import DEPARTING_EMAIL, INCOMING_EMAIL, make_user

HANDOVER = "00000000-0000-0000-0000-0000000000aa"
SUBMITTER = "11111111-1111-1111-1111-111111111111"
ADMIN_ID = "22222222-2222-2222-2222-222222222222"
DEPARTING_ID = "33333333-3333-3333-3333-333333333333"
INCOMING_ID = "44444444-4444-4444-4444-444444444444"


class GuideQuery:
  """Just enough of the Supabase query builder for the guide review route."""

  def __init__(self, rows):
    self.all = rows
    self.filters = []
    self.changes = None

  def select(self, *_):
    return self

  def update(self, changes):
    self.changes = dict(changes)
    return self

  def eq(self, column, value):
    self.filters.append(lambda row: str(row.get(column)) == str(value))
    return self

  def in_(self, column, values):
    allowed = {str(v) for v in values}
    self.filters.append(lambda row: str(row.get(column)) in allowed)
    return self

  def limit(self, _n):
    return self

  def execute(self):
    rows = [r for r in self.all if all(check(r) for check in self.filters)]
    if self.changes is not None:
      for row in rows:
        row.update(self.changes)
    return type("Result", (), {"data": [dict(r) for r in rows]})()


class GuideDB:
  def __init__(self):
    self.guides = [{
      "handover_id": HANDOVER, "content": "Step 1", "status": "in_review", "revision": 2,
      "submitted_by": SUBMITTER, "reviewed_by": None, "review_comment": None, "reviewed_at": None,
    }]

  def table(self, name):
    assert name == "handover_guides"
    return GuideQuery(self.guides)


@pytest.fixture(autouse=True)
def access(monkeypatch):
  fake_access.install(monkeypatch, [fake_access.handover(HANDOVER)], members={})


@pytest.fixture
def db(monkeypatch):
  database = GuideDB()
  monkeypatch.setattr(handover_workflow, "supabase_admin", database)
  return database


def make_client(user):
  app = FastAPI()
  app.include_router(handover_workflow.router)
  app.dependency_overrides[get_current_user] = lambda: user
  return TestClient(app)


ADMIN = make_user(ADMIN_ID, "admin@example.com", role=Role.admin)
DEPARTING = make_user(DEPARTING_ID, DEPARTING_EMAIL)
INCOMING = make_user(INCOMING_ID, INCOMING_EMAIL)
OUTSIDER = make_user("out_1", "outsider@example.com")
URL = f"/handovers/{HANDOVER}/guide/review"


def approve(user, revision=2):
  return make_client(user).post(URL, json={"revision": revision, "outcome": "approved"})


def reject(user, comment="Please add the vault steps.", revision=2):
  return make_client(user).post(
    URL, json={"revision": revision, "outcome": "changes_requested", "comment": comment}
  )


def test_admin_can_approve_a_guide_someone_else_submitted(db):
  res = approve(ADMIN)
  assert res.status_code == 200
  assert res.json()["status"] == "approved" and res.json()["reviewed_by"] == ADMIN_ID


def test_departing_employee_can_still_approve(db):
  assert approve(DEPARTING).status_code == 200


def test_incoming_employee_cannot_approve(db):
  assert approve(INCOMING).status_code == 403
  assert db.guides[0]["status"] == "in_review"


def test_people_outside_the_handover_cannot_approve(db):
  assert approve(OUTSIDER).status_code == 404


def test_submitter_cannot_approve_their_own_guide(db):
  admin_submitter = make_user(SUBMITTER, "admin@example.com", role=Role.admin)
  assert approve(admin_submitter).status_code == 403
  assert db.guides[0]["status"] == "in_review"


def test_admin_can_reject_with_a_comment(db):
  res = reject(ADMIN)
  assert res.status_code == 200
  assert res.json()["status"] == "changes_requested"
  assert res.json()["review_comment"] == "Please add the vault steps."


def test_reject_needs_a_comment(db):
  assert reject(ADMIN, comment="").status_code == 422
  assert db.guides[0]["status"] == "in_review"


def test_stale_revision_is_rejected(db):
  assert approve(ADMIN, revision=1).status_code == 409


def test_manually_edited_draft_can_still_be_submitted_and_approved(db):
  db.guides[0].update(status="draft", submitted_by=None)
  editor = make_client(DEPARTING)
  resource = f"/handovers/{HANDOVER}/guide"
  saved = editor.put(resource, json={"revision": 2, "content": "Updated manual guide"})
  assert saved.status_code == 200 and saved.json()["status"] == "draft"
  submitted = editor.post(resource + "/submit", json={"revision": saved.json()["revision"]})
  assert submitted.status_code == 200 and submitted.json()["status"] == "in_review"
  approved = approve(ADMIN, revision=submitted.json()["revision"])
  assert approved.status_code == 200 and approved.json()["status"] == "approved"
  assert approved.json()["content"] == "Updated manual guide"
