"""GET /gaps: gaps across every handover the user can access.

These tests run the real permissions.accessible_handover_ids; only its data
sources (permissions.supabase_admin and permissions.member_roles) are faked.
"""

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import permissions
from app.auth import get_current_user
from app.routers import gaps as gaps_router
from app.routers.gaps import get_db, router
from app.schemas import Role
from tests.fake_access import make_user
from tests.fake_gaps_db import FakeGapsDB, gap_row

H1 = "00000000-0000-0000-0000-0000000000a1"
H2 = "00000000-0000-0000-0000-0000000000a2"
H3 = "00000000-0000-0000-0000-0000000000a3"
SECRET_QUESTION = "Where is the ExampleCorp vault runbook kept?"
SECRET_ANSWER = "In the ExampleCorp operations folder under Runbooks."

HANDOVERS = [
  {"id": H1, "project_name": "Payments Service",
   "departing_employee": "departing1@example.com", "incoming_employee": "incoming1@example.com"},
  {"id": H2, "project_name": "Data warehouse rollout",
   "departing_employee": "departing2@example.com", "incoming_employee": "incoming2@example.com"},
  {"id": H3, "project_name": None,
   "departing_employee": "departing3@example.com", "incoming_employee": "incoming3@example.com"},
]

USERS = {
  "admin": make_user("u_admin", "admin@example.com", role=Role.admin),
  "departing1": make_user("u_departing1", "departing1@example.com"),
  "incoming2": make_user("u_incoming2", "incoming2@example.com"),
  "member": make_user("u_member", "member@example.com"),
  "member_all": make_user("u_member_all", "member-all@example.com"),
  "nobody": make_user("u_nobody", "nobody@example.com"),
}

MEMBERSHIPS = {
  "u_member": {H2: "viewer"},
  "u_member_all": {H1: "viewer", H2: "contributor", H3: "viewer"},
}


def gaps():
  return [
    gap_row(H1, "A: open five", times_asked=5, last_asked_at="2026-01-01T00:00:00+00:00"),
    gap_row(H1, SECRET_QUESTION, times_asked=3, status="answered", answer=SECRET_ANSWER,
            last_asked_at="2026-01-02T00:00:00+00:00"),
    gap_row(H1, "C: dismissed", times_asked=1, status="dismissed",
            last_asked_at="2026-01-03T00:00:00+00:00"),
    gap_row(H2, "D: open five, newer", times_asked=5, last_asked_at="2026-01-04T00:00:00+00:00"),
    gap_row(H2, "E: open two", times_asked=2, last_asked_at="2026-01-05T00:00:00+00:00"),
    gap_row(H3, "F: open seven", times_asked=7, last_asked_at="2026-01-06T00:00:00+00:00"),
  ]


@pytest.fixture
def db(monkeypatch):
  fake = FakeGapsDB(gaps(), handovers=HANDOVERS)
  # accessible_handover_ids reads handovers and memberships through these.
  monkeypatch.setattr(permissions, "supabase_admin", fake)
  monkeypatch.setattr(permissions, "member_roles", lambda user_id: dict(MEMBERSHIPS.get(user_id, {})))
  return fake


def client_for(db, who):
  app = FastAPI()
  app.include_router(router)
  app.dependency_overrides[get_current_user] = lambda: USERS[who]
  app.dependency_overrides[get_db] = lambda: db
  return TestClient(app)


def fetch(db, who, **params):
  res = client_for(db, who).get("/gaps", params=params)
  assert res.status_code == 200, res.text
  return res.json()


def questions(body):
  return [gap["question"] for gap in body["gaps"]]


def test_admin_sees_every_handover_sorted(db):
  body = fetch(db, "admin", status="all")

  assert questions(body) == [
    "F: open seven",
    "D: open five, newer",
    "A: open five",
    SECRET_QUESTION,
    "E: open two",
    "C: dismissed",
  ]
  assert body["counts"] == {"open": 4, "answered": 1, "dismissed": 1}


def test_default_status_is_open(db):
  assert questions(fetch(db, "admin")) == [
    "F: open seven", "D: open five, newer", "A: open five", "E: open two",
  ]


def test_items_include_handover_and_project_name(db):
  items = {gap["question"]: gap for gap in fetch(db, "admin", status="all")["gaps"]}

  assert items["A: open five"]["handover_id"] == H1
  assert items["A: open five"]["project_name"] == "Payments Service"
  assert items["D: open five, newer"]["project_name"] == "Data warehouse rollout"
  assert items["F: open seven"]["project_name"] == "Untitled handover"
  assert set(items["A: open five"]) == {
    "id", "handover_id", "project_name", "question", "times_asked", "status", "answer",
    "answered_at", "created_at", "last_asked_at",
  }


def test_departing_employee_sees_only_their_handover(db):
  body = fetch(db, "departing1", status="all")

  assert {gap["handover_id"] for gap in body["gaps"]} == {H1}
  assert body["counts"] == {"open": 1, "answered": 1, "dismissed": 1}


@pytest.mark.parametrize("who", ["member", "incoming2"])
def test_member_or_incoming_sees_only_their_handover(db, who):
  body = fetch(db, who, status="all")

  assert questions(body) == ["D: open five, newer", "E: open two"]
  assert body["counts"] == {"open": 2, "answered": 0, "dismissed": 0}


def test_user_without_handovers_gets_empty_list(db):
  res = client_for(db, "nobody").get("/gaps", params={"status": "all"})

  assert res.status_code == 200
  assert res.json() == {"gaps": [], "counts": {"open": 0, "answered": 0, "dismissed": 0}}


@pytest.mark.parametrize("status, expected", [
  ("answered", [SECRET_QUESTION]),
  ("dismissed", ["C: dismissed"]),
  ("open", ["F: open seven", "D: open five, newer", "A: open five", "E: open two"]),
])
def test_status_filter(db, status, expected):
  body = fetch(db, "admin", status=status)

  assert questions(body) == expected
  # Counts always cover every status.
  assert body["counts"] == {"open": 4, "answered": 1, "dismissed": 1}


def test_limit_keeps_the_top_items_and_full_counts(db):
  body = fetch(db, "admin", status="all", limit=2)

  assert questions(body) == ["F: open seven", "D: open five, newer"]
  assert body["counts"] == {"open": 4, "answered": 1, "dismissed": 1}


@pytest.mark.parametrize("params", [
  {"limit": 0},
  {"limit": 201},
  {"status": "closed"},
])
def test_invalid_query_params_are_422(db, params):
  assert client_for(db, "admin").get("/gaps", params=params).status_code == 422


def test_limit_200_is_allowed(db):
  assert len(fetch(db, "admin", status="all", limit=200)["gaps"]) == 6


def test_results_merge_correctly_across_id_chunks(db, monkeypatch):
  # One handover per chunk: results from three queries must be merged, re-sorted and cut.
  monkeypatch.setattr(gaps_router, "ID_CHUNK_SIZE", 1)
  before = db.selects
  body = fetch(db, "member_all", status="all", limit=3)

  assert questions(body) == ["F: open seven", "D: open five, newer", "A: open five"]
  assert body["counts"] == {"open": 4, "answered": 1, "dismissed": 1}
  # 3 chunks x (1 list + 3 count) queries.
  assert db.selects - before == 12


def test_question_and_answer_text_are_not_logged(db, caplog):
  with caplog.at_level(logging.DEBUG):
    fetch(db, "admin", status="all")

  assert SECRET_QUESTION not in caplog.text
  assert SECRET_ANSWER not in caplog.text


def test_gap_routes_still_work_next_to_list_route(db, monkeypatch):
  from tests import fake_access

  fake_access.install(monkeypatch, HANDOVERS)
  target = next(r["id"] for r in db.rows if r["question"] == "A: open five")
  client = client_for(db, "departing1")

  assert client.put(f"/gaps/{target}/answer", json={"answer": "Ask finance."}).status_code == 200
  assert client.patch(f"/gaps/{target}/status", json={"status": "dismissed"}).status_code == 409
  assert client.get(f"/gaps/{target}/answer").status_code == 405


def test_requires_login(db):
  app = FastAPI()
  app.include_router(router)
  app.dependency_overrides[get_db] = lambda: db
  assert TestClient(app).get("/gaps").status_code in (401, 403)
