import pytest

from app.gaps.service import (
  MAX_ATTEMPTS,
  GapRecordError,
  can_edit_gaps,
  normalize_question,
  record_gap,
)
from app.schemas import Role
from tests.fake_access import DEPARTING_EMAIL, INCOMING_EMAIL, handover, make_user
from tests.fake_gaps_db import FakeGapsDB, gap_row

HANDOVER = "00000000-0000-0000-0000-0000000000aa"
OTHER_HANDOVER = "00000000-0000-0000-0000-0000000000bb"
USER = "user_123"
QUESTION = "Who approves ExampleCorp invoice exceptions?"


def test_normalize_lowercases_trims_and_collapses_spaces():
  assert normalize_question("  Who  APPROVES\n invoices?\t") == "who approves invoices?"


def test_first_question_is_inserted():
  db = FakeGapsDB()
  gap, created = record_gap(db, HANDOVER, "  Who  approves ExampleCorp invoice exceptions? ", USER)

  assert created is True
  assert gap["question"] == QUESTION
  assert gap["times_asked"] == 1
  assert gap["status"] == "open"
  assert db.rows[0]["normalized_question"] == QUESTION.lower()
  assert db.rows[0]["created_by"] == USER


def test_returned_gap_has_no_internal_columns():
  gap, _ = record_gap(FakeGapsDB(), HANDOVER, QUESTION, USER)
  assert "normalized_question" not in gap
  assert "created_by" not in gap
  assert "answered_by" not in gap


def test_same_question_ignoring_case_and_spaces_is_counted_again():
  db = FakeGapsDB([gap_row(HANDOVER, QUESTION, last_asked_at="2026-01-01T00:00:00+00:00")])
  gap, created = record_gap(db, HANDOVER, "who APPROVES   examplecorp invoice exceptions?", USER)

  assert created is False
  assert gap["times_asked"] == 2
  assert gap["question"] == QUESTION
  assert gap["last_asked_at"] > "2026-01-01T00:00:00+00:00"
  assert len(db.rows) == 1


def test_dismissed_gap_stays_dismissed_when_asked_again():
  db = FakeGapsDB([gap_row(HANDOVER, QUESTION, status="dismissed")])
  gap, created = record_gap(db, HANDOVER, QUESTION, USER)

  assert created is False
  assert gap["status"] == "dismissed"
  assert gap["times_asked"] == 2


def test_same_question_in_another_handover_is_separate():
  db = FakeGapsDB([gap_row(OTHER_HANDOVER, QUESTION)])
  _, created = record_gap(db, HANDOVER, QUESTION, USER)

  assert created is True
  assert len(db.rows) == 2


def test_concurrent_first_insert_counts_instead_of_duplicating():
  db = FakeGapsDB()

  def other_request_inserts_first(fake):
    fake.before_insert = None
    fake.rows.append(gap_row(HANDOVER, QUESTION))

  db.before_insert = other_request_inserts_first
  gap, created = record_gap(db, HANDOVER, QUESTION, USER)

  assert created is False
  assert gap["times_asked"] == 2
  assert len(db.rows) == 1


def test_concurrent_increment_is_not_lost():
  db = FakeGapsDB([gap_row(HANDOVER, QUESTION)])

  def other_request_increments_first(fake):
    fake.before_update = None
    fake.rows[0]["times_asked"] += 1

  db.before_update = other_request_increments_first
  gap, created = record_gap(db, HANDOVER, QUESTION, USER)

  assert created is False
  assert gap["times_asked"] == 3


def test_gives_up_after_repeated_conflicts():
  db = FakeGapsDB([gap_row(HANDOVER, QUESTION)])
  calls = []

  def always_changes(fake):
    calls.append(1)
    fake.rows[0]["times_asked"] += 1

  db.before_update = always_changes
  with pytest.raises(GapRecordError):
    record_gap(db, HANDOVER, QUESTION, USER)
  assert len(calls) == MAX_ATTEMPTS


@pytest.mark.parametrize("question", ["", "   ", "x" * 1001])
def test_invalid_question_is_rejected(question):
  with pytest.raises(ValueError):
    record_gap(FakeGapsDB(), HANDOVER, question, USER)


@pytest.mark.parametrize("user, expected", [
  (make_user("u1", DEPARTING_EMAIL), True),
  (make_user("u2", "admin@example.com", role=Role.admin), True),
  (make_user("u3", INCOMING_EMAIL), False),
  (make_user("u4", "member@example.com"), False),
  (make_user("u5", DEPARTING_EMAIL, role=Role.viewer), False),
])
def test_can_edit_matches_handover_can_edit(user, expected):
  assert can_edit_gaps(handover(HANDOVER), user) is expected
