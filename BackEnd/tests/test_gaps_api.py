import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.routers.gaps import get_db, router
from app.schemas import Role
from tests import fake_access
from tests.fake_access import DEPARTING_EMAIL, INCOMING_EMAIL, make_user
from tests.fake_gaps_db import FakeGapsDB, gap_row

HANDOVER = "00000000-0000-0000-0000-0000000000aa"
OTHER_HANDOVER = "00000000-0000-0000-0000-0000000000bb"
MISSING = "00000000-0000-0000-0000-000000000999"
SECRET_QUESTION = "Where is the ExampleCorp vault runbook kept?"
SECRET_ANSWER = "In the ExampleCorp operations folder under Runbooks."

USERS = {
  "departing": make_user("u_departing", DEPARTING_EMAIL),
  "incoming": make_user("u_incoming", INCOMING_EMAIL),
  "contributor": make_user("u_contributor", "contributor@example.com"),
  "member_viewer": make_user("u_member_viewer", "viewer@example.com"),
  "app_viewer": make_user("u_app_viewer", DEPARTING_EMAIL, role=Role.viewer),
  "admin": make_user("u_admin", "admin@example.com", role=Role.admin),
  "outsider": make_user("u_outsider", "outsider@example.com"),
}


@pytest.fixture(autouse=True)
def access(monkeypatch):
  fake_access.install(
    monkeypatch,
    [
      fake_access.handover(HANDOVER),
      fake_access.handover(OTHER_HANDOVER, departing="x@example.com", incoming="y@example.com"),
    ],
    members={
      (HANDOVER, "u_contributor"): "contributor",
      (HANDOVER, "u_member_viewer"): "viewer",
    },
  )


@pytest.fixture
def db():
  return FakeGapsDB([
    gap_row(HANDOVER, "Open, asked twice?", times_asked=2,
            last_asked_at="2026-01-02T00:00:00+00:00"),
    gap_row(HANDOVER, "Open, asked twice, newer?", times_asked=2,
            last_asked_at="2026-01-05T00:00:00+00:00"),
    gap_row(HANDOVER, "Answered, asked five times?", times_asked=5, status="answered",
            answer="Sample answer."),
    gap_row(HANDOVER, "Dismissed?", status="dismissed"),
    gap_row(OTHER_HANDOVER, "Other handover?"),
  ])


def client_for(db, who="departing"):
  app = FastAPI()
  app.include_router(router)
  app.dependency_overrides[get_current_user] = lambda: USERS[who]
  app.dependency_overrides[get_db] = lambda: db
  return TestClient(app)


def gap_id(db, question):
  return next(r["id"] for r in db.rows if r["question"] == question)


# ---------- list ----------

def test_list_is_sorted_with_counts(db):
  res = client_for(db).get(f"/handovers/{HANDOVER}/gaps")

  assert res.status_code == 200
  body = res.json()
  assert [g["question"] for g in body["gaps"]] == [
    "Answered, asked five times?",
    "Open, asked twice, newer?",
    "Open, asked twice?",
    "Dismissed?",
  ]
  assert body["counts"] == {"open": 2, "answered": 1, "dismissed": 1}


def test_list_hides_internal_columns(db):
  gap = client_for(db).get(f"/handovers/{HANDOVER}/gaps").json()["gaps"][0]
  assert set(gap) == {
    "id", "handover_id", "question", "times_asked", "status", "answer",
    "answered_at", "created_at", "last_asked_at",
  }


@pytest.mark.parametrize("who", ["incoming", "contributor", "member_viewer", "app_viewer", "admin"])
def test_anyone_with_handover_access_can_list(db, who):
  assert client_for(db, who).get(f"/handovers/{HANDOVER}/gaps").status_code == 200


def test_list_without_access_is_404(db):
  assert client_for(db, "outsider").get(f"/handovers/{HANDOVER}/gaps").status_code == 404
  assert client_for(db).get(f"/handovers/{MISSING}/gaps").status_code == 404


def test_empty_list(db):
  db.rows = []
  body = client_for(db).get(f"/handovers/{HANDOVER}/gaps").json()
  assert body == {"gaps": [], "counts": {"open": 0, "answered": 0, "dismissed": 0}}


# ---------- add ----------

def test_add_new_gap_returns_201(db):
  res = client_for(db).post(f"/handovers/{HANDOVER}/gaps", json={"question": "  A new question? "})

  assert res.status_code == 201
  body = res.json()
  assert body["created"] is True
  assert body["gap"]["question"] == "A new question?"
  assert body["gap"]["times_asked"] == 1
  assert db.rows[-1]["created_by"] == "u_departing"


def test_add_existing_question_counts_it_again(db):
  res = client_for(db).post(f"/handovers/{HANDOVER}/gaps", json={"question": "open,  ASKED twice?"})

  assert res.status_code == 200
  assert res.json()["created"] is False
  assert res.json()["gap"]["times_asked"] == 3
  assert len(db.rows) == 5


@pytest.mark.parametrize("who", ["incoming", "contributor", "admin"])
def test_writers_can_add(db, who):
  res = client_for(db, who).post(f"/handovers/{HANDOVER}/gaps", json={"question": "New?"})
  assert res.status_code == 201


@pytest.mark.parametrize("who", ["member_viewer", "app_viewer"])
def test_viewers_cannot_add(db, who):
  res = client_for(db, who).post(f"/handovers/{HANDOVER}/gaps", json={"question": "New?"})
  assert res.status_code == 403
  assert len(db.rows) == 5


def test_add_without_access_is_404(db):
  res = client_for(db, "outsider").post(f"/handovers/{HANDOVER}/gaps", json={"question": "New?"})
  assert res.status_code == 404
  assert len(db.rows) == 5


@pytest.mark.parametrize("body", [
  {"question": ""},
  {"question": "   "},
  {"question": "x" * 1001},
  {},
  {"question": "Ok?", "status": "answered"},
])
def test_add_rejects_invalid_bodies(db, body):
  assert client_for(db).post(f"/handovers/{HANDOVER}/gaps", json=body).status_code == 422


def test_add_database_error_returns_500_without_text(db, caplog):
  db.fail_with = RuntimeError(f"boom {SECRET_QUESTION}")
  db.rows = []
  with caplog.at_level(logging.DEBUG):
    res = client_for(db).post(f"/handovers/{HANDOVER}/gaps", json={"question": SECRET_QUESTION})

  assert res.status_code == 500
  assert SECRET_QUESTION not in res.text
  assert SECRET_QUESTION not in caplog.text


# ---------- answer ----------

def test_departing_can_answer_open_gap(db):
  target = gap_id(db, "Open, asked twice?")
  res = client_for(db).put(f"/gaps/{target}/answer", json={"answer": "  Ask finance.  "})

  assert res.status_code == 200
  gap = res.json()
  assert gap["status"] == "answered"
  assert gap["answer"] == "Ask finance."
  assert gap["answered_at"] is not None
  row = next(r for r in db.rows if r["id"] == target)
  assert row["answered_by"] == "u_departing"


def test_answer_can_be_edited(db):
  target = gap_id(db, "Answered, asked five times?")
  res = client_for(db, "admin").put(f"/gaps/{target}/answer", json={"answer": "Updated."})

  assert res.status_code == 200
  assert res.json()["answer"] == "Updated."
  assert next(r for r in db.rows if r["id"] == target)["answered_by"] == "u_admin"


@pytest.mark.parametrize("who", ["incoming", "contributor", "member_viewer", "app_viewer"])
def test_only_departing_or_admin_can_answer(db, who):
  target = gap_id(db, "Open, asked twice?")
  res = client_for(db, who).put(f"/gaps/{target}/answer", json={"answer": "Nope."})

  assert res.status_code == 403
  assert next(r for r in db.rows if r["id"] == target)["status"] == "open"


def test_answer_without_access_or_missing_gap_is_404(db):
  target = gap_id(db, "Open, asked twice?")
  assert client_for(db, "outsider").put(f"/gaps/{target}/answer", json={"answer": "x"}).status_code == 404
  assert client_for(db).put(f"/gaps/{MISSING}/answer", json={"answer": "x"}).status_code == 404


def test_gap_in_another_handover_is_404(db):
  target = gap_id(db, "Other handover?")
  assert client_for(db).put(f"/gaps/{target}/answer", json={"answer": "x"}).status_code == 404


@pytest.mark.parametrize("body", [{"answer": ""}, {"answer": "  "}, {"answer": "x" * 5001}, {}])
def test_answer_rejects_invalid_bodies(db, body):
  target = gap_id(db, "Open, asked twice?")
  assert client_for(db).put(f"/gaps/{target}/answer", json=body).status_code == 422


def test_answer_text_is_never_logged(db, caplog):
  target = gap_id(db, "Open, asked twice?")
  with caplog.at_level(logging.DEBUG):
    client_for(db).put(f"/gaps/{target}/answer", json={"answer": SECRET_ANSWER})
    client_for(db).post(f"/handovers/{HANDOVER}/gaps", json={"question": SECRET_QUESTION})

  assert SECRET_ANSWER not in caplog.text
  assert SECRET_QUESTION not in caplog.text


# ---------- status ----------

def test_dismiss_open_gap(db):
  target = gap_id(db, "Open, asked twice?")
  res = client_for(db).patch(f"/gaps/{target}/status", json={"status": "dismissed"})

  assert res.status_code == 200
  assert res.json()["status"] == "dismissed"


def test_reopen_dismissed_gap(db):
  target = gap_id(db, "Dismissed?")
  res = client_for(db, "admin").patch(f"/gaps/{target}/status", json={"status": "open"})

  assert res.status_code == 200
  assert res.json()["status"] == "open"


@pytest.mark.parametrize("question, requested", [
  ("Open, asked twice?", "open"),
  ("Open, asked twice?", "answered"),
  ("Dismissed?", "dismissed"),
  ("Dismissed?", "answered"),
  ("Answered, asked five times?", "dismissed"),
  ("Answered, asked five times?", "open"),
])
def test_other_transitions_are_409(db, question, requested):
  target = gap_id(db, question)
  before = next(r for r in db.rows if r["id"] == target)["status"]
  res = client_for(db).patch(f"/gaps/{target}/status", json={"status": requested})

  assert res.status_code == 409
  assert next(r for r in db.rows if r["id"] == target)["status"] == before


def test_status_changed_meanwhile_is_409(db):
  target = gap_id(db, "Open, asked twice?")

  def someone_answers_first(fake):
    fake.before_update = None
    row = next(r for r in fake.rows if r["id"] == target)
    row.update(status="answered", answer="Answered elsewhere.")

  db.before_update = someone_answers_first
  res = client_for(db).patch(f"/gaps/{target}/status", json={"status": "dismissed"})

  assert res.status_code == 409
  assert next(r for r in db.rows if r["id"] == target)["status"] == "answered"


def test_unknown_status_is_422(db):
  target = gap_id(db, "Open, asked twice?")
  assert client_for(db).patch(f"/gaps/{target}/status", json={"status": "closed"}).status_code == 422


@pytest.mark.parametrize("who", ["incoming", "contributor", "member_viewer", "app_viewer"])
def test_only_departing_or_admin_can_change_status(db, who):
  target = gap_id(db, "Open, asked twice?")
  assert client_for(db, who).patch(
    f"/gaps/{target}/status", json={"status": "dismissed"}
  ).status_code == 403


def test_status_without_access_is_404(db):
  target = gap_id(db, "Open, asked twice?")
  assert client_for(db, "outsider").patch(
    f"/gaps/{target}/status", json={"status": "dismissed"}
  ).status_code == 404


def test_requires_login(db):
  app = FastAPI()
  app.include_router(router)
  app.dependency_overrides[get_db] = lambda: db
  res = TestClient(app).get(f"/handovers/{HANDOVER}/gaps")
  assert res.status_code in (401, 403)
