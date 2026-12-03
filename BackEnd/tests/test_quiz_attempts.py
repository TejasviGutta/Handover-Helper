"""Tests for taking and grading quizzes."""

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.quiz.grading import UnknownQuestionError, grade, percent_of
from app.quiz.schemas import AnswerIn
from app.routers.quizzes import get_db, router
from app.schemas import Role
from tests import fake_access
from tests.fake_access import DEPARTING_EMAIL, INCOMING_EMAIL, make_user
from tests.fake_db import FakeDB, FakeQuery

HANDOVER = "00000000-0000-0000-0000-0000000000aa"
QUIZ = "00000000-0000-0000-0000-0000000000b1"
DRAFT = "00000000-0000-0000-0000-0000000000b2"
Q1 = "00000000-0000-0000-0000-0000000000c1"
Q2 = "00000000-0000-0000-0000-0000000000c2"
Q3 = "00000000-0000-0000-0000-0000000000c3"


class SavingQuery(FakeQuery):
  """FakeQuery that can insert rows and keeps them in the shared table."""

  def __init__(self, table):
    super().__init__(table)
    self.table = table
    self.pending = None

  def insert(self, row):
    self.pending = dict(row)
    return self

  def execute(self):
    if self.pending is not None:
      row = {
        "id": str(uuid.uuid4()),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        **self.pending,
      }
      self.table.append(row)
      return SimpleNamespace(data=[dict(row)])
    return super().execute()


class AttemptDB(FakeDB):
  def __init__(self, **tables):
    super().__init__(**tables)
    self.tables.setdefault("quiz_attempts", [])

  def table(self, name):
    return SavingQuery(self.tables.setdefault(name, []))


def question(qid, position, correct, explanation=None):
  return {
    "id": qid, "quiz_id": QUIZ, "position": position, "prompt": f"Question {position}?",
    "options": ["A", "B", "C", "D"], "correct_index": correct, "explanation": explanation,
  }


@pytest.fixture(autouse=True)
def access(monkeypatch):
  fake_access.install(monkeypatch, [fake_access.handover(HANDOVER)], members={})


@pytest.fixture
def db():
  return AttemptDB(
    quizzes=[
      {"id": QUIZ, "handover_id": HANDOVER, "owner_id": "user_123", "title": "Handover quiz",
       "status": "published", "question_count": 3},
      {"id": DRAFT, "handover_id": HANDOVER, "owner_id": "user_123", "title": "Not ready",
       "status": "draft", "question_count": 1},
    ],
    quiz_questions=[
      question(Q1, 0, 1, "Because B."),
      question(Q2, 1, 2),
      question(Q3, 2, 0),
    ],
  )


def make_client(db, user):
  app = FastAPI()
  app.include_router(router)
  app.dependency_overrides[get_current_user] = lambda: user
  app.dependency_overrides[get_db] = lambda: db
  return TestClient(app)


INCOMING = make_user("user_456", INCOMING_EMAIL)
OUTSIDER = make_user("outsider", "outsider@example.com")


def answers(*picks):
  return {"answers": [{"question_id": q, "selected_index": i} for q, i in picks]}


# ---------- grading logic ----------

def test_grade_counts_correct_answers_in_quiz_order():
  rows = [question(Q2, 1, 2), question(Q1, 0, 1)]
  score, total, results = grade(rows, [AnswerIn(question_id=Q1, selected_index=1),
                                       AnswerIn(question_id=Q2, selected_index=0)])
  assert (score, total) == (1, 2)
  assert [r["question_id"] for r in results] == [Q1, Q2]
  assert [r["is_correct"] for r in results] == [True, False]


def test_unanswered_questions_count_as_wrong():
  score, total, results = grade([question(Q1, 0, 1), question(Q2, 1, 2)],
                                [AnswerIn(question_id=Q1, selected_index=1)])
  assert (score, total) == (1, 2)
  assert results[1]["selected_index"] is None and results[1]["is_correct"] is False


def test_unknown_question_is_rejected():
  with pytest.raises(UnknownQuestionError):
    grade([question(Q1, 0, 1)], [AnswerIn(question_id=Q2, selected_index=0)])


def test_percent_rounds_and_handles_zero():
  assert percent_of(2, 3) == 67
  assert percent_of(0, 0) == 0


# ---------- take ----------

def test_take_hides_correct_answers(db):
  res = make_client(db, INCOMING).get(f"/quizzes/{QUIZ}/take")
  assert res.status_code == 200
  body = res.json()
  assert len(body["questions"]) == 3
  text = res.text
  assert "correct" not in text and "explanation" not in text


def test_take_draft_is_blocked(db):
  assert make_client(db, INCOMING).get(f"/quizzes/{DRAFT}/take").status_code == 409


def test_take_requires_handover_access(db):
  assert make_client(db, OUTSIDER).get(f"/quizzes/{QUIZ}/take").status_code == 404


# ---------- submit ----------

def test_submit_grades_and_saves_attempt(db):
  res = make_client(db, INCOMING).post(
    f"/quizzes/{QUIZ}/attempts", json=answers((Q1, 1), (Q2, 0), (Q3, 0))
  )
  assert res.status_code == 201
  body = res.json()
  assert (body["score"], body["total"], body["percent"]) == (2, 3, 67)
  assert body["results"][0]["explanation"] == "Because B."
  saved = db.tables["quiz_attempts"]
  assert len(saved) == 1 and saved[0]["user_id"] == INCOMING.id and saved[0]["score"] == 2


def test_submit_ignores_client_claimed_score(db):
  payload = answers((Q1, 3))
  payload["score"] = 99
  assert make_client(db, INCOMING).post(f"/quizzes/{QUIZ}/attempts", json=payload).status_code == 422


def test_submit_rejects_foreign_question(db):
  other = "00000000-0000-0000-0000-0000000000ff"
  res = make_client(db, INCOMING).post(f"/quizzes/{QUIZ}/attempts", json=answers((other, 0)))
  assert res.status_code == 422 and not db.tables["quiz_attempts"]


def test_submit_rejects_duplicate_answers(db):
  res = make_client(db, INCOMING).post(f"/quizzes/{QUIZ}/attempts", json=answers((Q1, 0), (Q1, 1)))
  assert res.status_code == 422


def test_submit_rejects_bad_option_index(db):
  assert make_client(db, INCOMING).post(
    f"/quizzes/{QUIZ}/attempts", json=answers((Q1, 4))
  ).status_code == 422


def test_submit_to_draft_or_without_access_is_blocked(db):
  assert make_client(db, INCOMING).post(
    f"/quizzes/{DRAFT}/attempts", json=answers((Q1, 0))
  ).status_code == 409
  assert make_client(db, OUTSIDER).post(
    f"/quizzes/{QUIZ}/attempts", json=answers((Q1, 0))
  ).status_code == 404


# ---------- history ----------

def test_attempts_list_only_shows_my_own(db):
  make_client(db, INCOMING).post(f"/quizzes/{QUIZ}/attempts", json=answers((Q1, 1)))
  db.tables["quiz_attempts"].append({
    "id": str(uuid.uuid4()), "quiz_id": QUIZ, "user_id": "someone_else",
    "score": 3, "total": 3, "completed_at": datetime.now(timezone.utc).isoformat(),
  })
  res = make_client(db, INCOMING).get(f"/quizzes/{QUIZ}/attempts")
  assert res.status_code == 200 and len(res.json()) == 1


@pytest.mark.parametrize(("reviewer", "expected"), [
  (make_user("admin", "admin@example.com", Role.admin), 200),
  (make_user("manager", DEPARTING_EMAIL, Role.manager), 200),
  (make_user("manager", "other@example.com", Role.manager), 404),
  (INCOMING, 403),
])
def test_assessment_results_are_scoped_to_authorized_reviewers(db, reviewer, expected):
  db.tables["profiles"] = [{"id": INCOMING.id, "full_name": "Incoming Employee", "email": INCOMING_EMAIL}]
  make_client(db, INCOMING).post(f"/quizzes/{QUIZ}/attempts", json=answers((Q1, 1)))
  response = make_client(db, reviewer).get(f"/quizzes/{QUIZ}/results")
  assert response.status_code == expected
  if expected == 200:
    result, = response.json()
    assert result["participant"] == "Incoming Employee"
    assert result["score"] == 1 and result["total"] == 3
    assert "answers" not in result
