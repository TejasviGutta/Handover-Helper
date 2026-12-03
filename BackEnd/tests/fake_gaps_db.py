"""In-memory stand-in for the Supabase client, for the knowledge_gaps table only.

Mirrors the parts of supabase/migrations/202612020001_knowledge_gaps.sql that the
code relies on: column defaults and the unique (handover_id, normalized_question)
constraint. Hooks let tests simulate a concurrent request.
"""

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from postgrest.exceptions import APIError


def now_iso():
  return datetime.now(timezone.utc).isoformat()


def gap_row(handover_id, question, times_asked=1, status="open", answer=None,
            last_asked_at=None, **extra):
  stamp = last_asked_at or now_iso()
  row = {
    "id": str(uuid.uuid4()),
    "handover_id": str(handover_id),
    "question": question,
    "normalized_question": " ".join(question.split()).lower(),
    "times_asked": times_asked,
    "status": status,
    "answer": answer,
    "answered_by": None,
    "answered_at": now_iso() if status == "answered" else None,
    "created_by": None,
    "created_at": stamp,
    "last_asked_at": stamp,
  }
  row.update(extra)
  return row


class _Query:
  def __init__(self, db):
    self.db = db
    self.op = "select"
    self.values = None
    self.filters = []
    self.orders = []
    self.window = None
    self.max_rows = None

  def select(self, *_):
    return self

  def insert(self, values):
    self.op, self.values = "insert", dict(values)
    return self

  def update(self, values):
    self.op, self.values = "update", dict(values)
    return self

  def eq(self, column, value):
    self.filters.append((column, str(value)))
    return self

  def order(self, column, desc=False):
    self.orders.append((column, desc))
    return self

  def range(self, start, end):
    self.window = (start, end)
    return self

  def limit(self, n):
    self.max_rows = n
    return self

  def _matches(self, row):
    return all(str(row.get(column)) == value for column, value in self.filters)

  def execute(self):
    if self.op == "insert":
      return SimpleNamespace(data=[dict(self.db._insert(self.values))])
    if self.op == "update":
      return SimpleNamespace(data=[dict(r) for r in self.db._update(self._matches, self.values)])

    rows = [r for r in self.db.rows if self._matches(r)]
    for column, desc in reversed(self.orders):
      rows.sort(key=lambda r: r[column], reverse=desc)
    if self.window:
      rows = rows[self.window[0]:self.window[1] + 1]
    if self.max_rows is not None:
      rows = rows[:self.max_rows]
    return SimpleNamespace(data=[dict(r) for r in rows])


class FakeGapsDB:
  def __init__(self, rows=None):
    self.rows = [dict(r) for r in rows or []]
    # Optional callables run just before an insert/update, to simulate a
    # concurrent request changing the table in between.
    self.before_insert = None
    self.before_update = None
    # Set to an exception to make the next write fail.
    self.fail_with = None

  def table(self, name):
    assert name == "knowledge_gaps"
    return _Query(self)

  def _insert(self, values):
    if self.before_insert:
      self.before_insert(self)
    if self.fail_with:
      raise self.fail_with
    key = (str(values["handover_id"]), values["normalized_question"])
    if any((r["handover_id"], r["normalized_question"]) == key for r in self.rows):
      raise APIError({
        "code": "23505",
        "message": "duplicate key value violates unique constraint",
        "details": None,
        "hint": None,
      })
    stamp = now_iso()
    row = {
      "id": str(uuid.uuid4()),
      "times_asked": 1,
      "status": "open",
      "answer": None,
      "answered_by": None,
      "answered_at": None,
      "created_at": stamp,
      "last_asked_at": stamp,
      **values,
    }
    self.rows.append(row)
    return row

  def _update(self, matches, values):
    if self.before_update:
      self.before_update(self)
    if self.fail_with:
      raise self.fail_with
    updated = []
    for row in self.rows:
      if matches(row):
        row.update(values)
        updated.append(row)
    return updated
