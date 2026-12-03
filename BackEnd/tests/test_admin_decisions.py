"""Tests for the Admin page feeds (decisions and guides in review)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.routers import admin
from app.schemas import Role
from tests.fake_access import make_user
from tests.fake_db import FakeDB

H1 = "00000000-0000-0000-0000-0000000000a1"
H2 = "00000000-0000-0000-0000-0000000000a2"
U1 = "00000000-0000-0000-0000-0000000000e1"


class DecisionDB(FakeDB):
  """FakeDB plus the tables the admin feed reads."""

  def __init__(self):
    super().__init__(
      decisions=[
        {"id": "d1", "handover_id": H1, "decision_date": "2026-11-01", "created_at": "2026-11-01T10:00:00",
         "title": "Moved billing jobs to nightly batch", "decided_by": U1},
        {"id": "d2", "handover_id": H2, "decision_date": "2026-11-20", "created_at": "2026-11-20T10:00:00",
         "title": "Chose Postgres for reporting", "decided_by": U1},
      ],
      handovers=[
        {"id": H1, "project_name": "Payments Service"},
        {"id": H2, "project_name": "Data Warehouse"},
      ],
      profiles=[{"id": U1, "email": "luis@example.com", "full_name": "Luis Ortega"}],
      handover_guides=[
        {"handover_id": H2, "status": "in_review", "revision": 2, "submitted_by": U1},
        {"handover_id": H1, "status": "in_review", "revision": 1, "submitted_by": U1},
        {"handover_id": "00000000-0000-0000-0000-0000000000a3", "status": "draft", "revision": 1, "submitted_by": None},
      ],
    )


@pytest.fixture
def db(monkeypatch):
  database = DecisionDB()
  monkeypatch.setattr(admin, "supabase_admin", database)
  return database


@pytest.fixture
def make_client(monkeypatch):
  """visible: the handover ids the user may see, or None for an admin (all of them)."""

  def build(user, visible):
    monkeypatch.setattr(admin, "accessible_handover_ids", lambda _user: visible)
    app = FastAPI()
    app.include_router(admin.router)
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)

  return build


ADMIN = make_user("admin_1", "admin@example.com", role=Role.admin)
MANAGER = make_user("mgr_1", "manager@example.com", role=Role.manager)
EMPLOYEE = make_user("emp_1", "departing@example.com")
VIEWER = make_user("view_1", "viewer@example.com", role=Role.viewer)


def test_admin_sees_decisions_from_every_handover_newest_first(db, make_client):
  res = make_client(ADMIN, None).get("/admin/decisions")
  assert res.status_code == 200
  body = res.json()
  assert [row["title"] for row in body] == ["Chose Postgres for reporting", "Moved billing jobs to nightly batch"]
  assert body[0]["project"] == "Data Warehouse" and body[0]["by"] == "Luis Ortega"
  assert body[0]["date"] == "2026-11-20"


def test_managers_only_see_their_own_handovers(db, make_client):
  res = make_client(MANAGER, [H1]).get("/admin/decisions")
  assert [row["project"] for row in res.json()] == ["Payments Service"]


def test_user_with_no_handovers_gets_an_empty_list(db, make_client):
  assert make_client(MANAGER, []).get("/admin/decisions").json() == []


def test_limit_is_validated(db, make_client):
  assert make_client(ADMIN, None).get("/admin/decisions?limit=0").status_code == 422
  assert len(make_client(ADMIN, None).get("/admin/decisions?limit=1").json()) == 1


def test_reviews_lists_only_guides_waiting_for_review_sorted_by_project(db, make_client):
  res = make_client(ADMIN, None).get("/admin/reviews")
  assert res.status_code == 200
  assert [row["project"] for row in res.json()] == ["Data Warehouse", "Payments Service"]
  assert res.json()[0] == {
    "handover_id": H2, "project": "Data Warehouse", "by": "Luis Ortega",
    "submitted_by_id": U1, "revision": 2,
  }


def test_reviews_are_limited_to_the_users_handovers(db, make_client):
  res = make_client(MANAGER, [H1]).get("/admin/reviews")
  assert [row["project"] for row in res.json()] == ["Payments Service"]
  assert make_client(MANAGER, []).get("/admin/reviews").json() == []


def test_employees_and_viewers_cannot_use_the_admin_feeds(db, make_client):
  for user in (EMPLOYEE, VIEWER):
    for path in ("/admin/decisions", "/admin/reviews"):
      assert make_client(user, [H1, H2]).get(path).status_code == 403