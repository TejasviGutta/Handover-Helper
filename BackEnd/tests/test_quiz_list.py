import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.routers.quizzes import get_db, router
from app.schemas import Role
from tests import fake_access
from tests.fake_access import DEPARTING_EMAIL, INCOMING_EMAIL, make_user
from tests.fake_db import FakeDB

HANDOVER = "00000000-0000-0000-0000-0000000000aa"
OTHER_HANDOVER = "00000000-0000-0000-0000-0000000000bb"
OWNER = "user_123"
TEAMMATE = "user_456"
OUTSIDER = "user_789"

USERS = {
  OWNER: make_user(OWNER, DEPARTING_EMAIL, role=Role.manager),
  TEAMMATE: make_user(TEAMMATE, INCOMING_EMAIL),
  OUTSIDER: make_user(OUTSIDER, "outsider@example.com"),
}


@pytest.fixture(autouse=True)
def access(monkeypatch):
  fake_access.install(
    monkeypatch,
    [
      fake_access.handover(HANDOVER),
      fake_access.handover(OTHER_HANDOVER, departing="x@example.com", incoming="y@example.com"),
    ],
  )


def quiz(id_suffix, handover_id=HANDOVER, owner_id=OWNER, updated_at="2026-01-01T00:00:00+00:00",
         status="draft", title="Sample quiz", question_count=2):
  return {
    "id": f"00000000-0000-0000-0000-0000000001{id_suffix}",
    "handover_id": handover_id,
    "owner_id": owner_id,
    "title": title,
    "status": status,
    "difficulty": "balanced",
    "question_count": question_count,
    "created_at": "2026-01-01T00:00:00+00:00",
    "updated_at": updated_at,
  }


def make_db(quizzes):
  return FakeDB(quizzes=quizzes)


def client_for(db, user=OWNER):
  current = USERS[user] if isinstance(user, str) else user
  app = FastAPI()
  app.include_router(router)
  app.dependency_overrides[get_current_user] = lambda: current
  app.dependency_overrides[get_db] = lambda: db
  return TestClient(app)


def test_lists_quizzes_newest_first():
  db = make_db([
    quiz("01", updated_at="2026-01-01T00:00:00+00:00", title="Older"),
    quiz("02", updated_at="2026-03-01T00:00:00+00:00", title="Newest", status="published"),
    quiz("03", updated_at="2026-02-01T00:00:00+00:00", title="Middle"),
  ])
  response = client_for(db).get("/quizzes", params={"handover_id": HANDOVER})

  assert response.status_code == 200
  data = response.json()
  assert [row["title"] for row in data] == ["Newest", "Middle", "Older"]
  assert set(data[0]) == {"id", "title", "status", "question_count", "updated_at", "is_mine"}
  assert data[0]["status"] == "published"
  assert data[0]["question_count"] == 2


def test_includes_other_owners_with_is_mine_and_no_owner_details():
  db = make_db([
    quiz("01", title="Mine", updated_at="2026-02-01T00:00:00+00:00"),
    quiz("02", owner_id=TEAMMATE, title="Teammate's"),
    quiz("03", handover_id=OTHER_HANDOVER, title="Other handover"),
  ])
  response = client_for(db).get("/quizzes", params={"handover_id": HANDOVER})

  assert response.status_code == 200
  data = response.json()
  assert [(row["title"], row["is_mine"]) for row in data] == [("Mine", True), ("Teammate's", False)]
  assert TEAMMATE not in response.text
  assert INCOMING_EMAIL not in response.text


def test_is_mine_is_relative_to_the_caller():
  db = make_db([quiz("01", title="Owner's", status="published")])
  response = client_for(db, TEAMMATE).get("/quizzes", params={"handover_id": HANDOVER})

  assert response.status_code == 200
  assert [(row["title"], row["is_mine"]) for row in response.json()] == [("Owner's", False)]


def test_member_and_viewer_can_list(monkeypatch):
  fake_access.install(
    monkeypatch, [fake_access.handover(HANDOVER)], members={(HANDOVER, OUTSIDER): "viewer"}
  )
  db = make_db([quiz("01")])

  assert client_for(db, OUTSIDER).get("/quizzes", params={"handover_id": HANDOVER}).status_code == 200
  app_viewer = make_user(TEAMMATE, INCOMING_EMAIL, role=Role.viewer)
  assert client_for(db, app_viewer).get(
    "/quizzes", params={"handover_id": HANDOVER}
  ).status_code == 200


def test_employee_list_only_contains_published_quizzes_from_the_requested_handover():
  db = make_db([
    quiz("01", title="Draft"),
    quiz("02", title="Published", status="published"),
    quiz("03", handover_id=OTHER_HANDOVER, title="Other handover", status="published"),
  ])
  response = client_for(db, TEAMMATE).get("/quizzes", params={"handover_id": HANDOVER})

  assert response.status_code == 200
  assert [row["title"] for row in response.json()] == ["Published"]


def test_admin_can_list_any_handover():
  db = make_db([quiz("01", handover_id=OTHER_HANDOVER)])
  admin = make_user("admin_1", "admin@example.com", role=Role.admin)
  response = client_for(db, admin).get("/quizzes", params={"handover_id": OTHER_HANDOVER})

  assert response.status_code == 200
  assert len(response.json()) == 1


def test_empty_list_when_no_quizzes():
  response = client_for(make_db([])).get("/quizzes", params={"handover_id": HANDOVER})

  assert response.status_code == 200
  assert response.json() == []


def test_handover_without_access_returns_404():
  db = make_db([quiz("01")])
  response = client_for(db, OUTSIDER).get("/quizzes", params={"handover_id": HANDOVER})

  assert response.status_code == 404


def test_unknown_handover_returns_404():
  response = client_for(make_db([])).get(
    "/quizzes", params={"handover_id": "00000000-0000-0000-0000-0000000000ff"}
  )

  assert response.status_code == 404


def test_missing_or_invalid_handover_id_returns_422():
  client = client_for(make_db([]))

  assert client.get("/quizzes").status_code == 422
  assert client.get("/quizzes", params={"handover_id": "not-a-uuid"}).status_code == 422
