"""Database access for saved quizzes.

The backend client uses the service role key, so row level security does NOT
apply here. Callers must check access before using these methods.
"""

from typing import Any
from uuid import UUID

from app.quiz.schemas import QuizOut, QuizSave, QuizSummary


class QuizRepository:
  def __init__(self, client: Any) -> None:
    self.client = client

  def documents_belong_to_handover(self, handover_id: UUID, document_ids: list[UUID]) -> bool:
    if not document_ids:
      return True
    wanted = {str(doc_id) for doc_id in document_ids}
    rows = (
      self.client.table("documents")
      .select("id")
      .in_("id", sorted(wanted))
      .eq("handover_id", str(handover_id))
      .execute()
      .data
    ) or []
    return {row["id"] for row in rows} == wanted

  def save(
    self,
    *,
    quiz_id: UUID | None,
    handover_id: UUID,
    owner_id: str,
    data: QuizSave,
  ) -> UUID:
    """Create (quiz_id=None) or fully replace a quiz in one transaction."""
    params = {
      "p_quiz_id": str(quiz_id) if quiz_id else None,
      "p_handover_id": str(handover_id),
      "p_owner_id": str(owner_id),
      "p_title": data.title,
      "p_status": data.status,
      "p_difficulty": data.difficulty.value,
      "p_document_ids": [str(doc_id) for doc_id in data.document_ids],
      "p_questions": [question.model_dump(mode="json") for question in data.questions],
    }
    result = self.client.rpc("save_quiz", params).execute().data
    return UUID(str(result))

  def list_for_handover(
    self, handover_id: UUID, current_user_id: str, *, published_only: bool
  ) -> list[QuizSummary]:
    """Quizzes in one handover, newest first.

    owner_id is only used to set is_mine; it is never returned.
    """
    query = (
      self.client.table("quizzes")
      .select("id, title, status, question_count, updated_at, owner_id")
      .eq("handover_id", str(handover_id))
    )
    if published_only:
      query = query.eq("status", "published")
    rows = query.order("updated_at", desc=True).execute().data or []
    return [
      QuizSummary(
        id=row["id"],
        title=row["title"],
        status=row["status"],
        question_count=row["question_count"],
        updated_at=row["updated_at"],
        is_mine=str(row["owner_id"]) == str(current_user_id),
      )
      for row in rows
    ]

  def get_access_info(self, quiz_id: UUID) -> dict | None:
    """Return quiz metadata for authorization without loading questions."""
    rows = (
      self.client.table("quizzes")
      .select("id, handover_id, owner_id, status")
      .eq("id", str(quiz_id))
      .limit(1)
      .execute()
      .data
    )
    return rows[0] if rows else None

  def get(self, quiz_id: UUID) -> QuizOut | None:
    rows = (
      self.client.table("quizzes")
      .select("id, handover_id, title, status, difficulty, question_count, created_at, updated_at")
      .eq("id", str(quiz_id))
      .limit(1)
      .execute()
      .data
    )
    if not rows:
      return None

    questions = (
      self.client.table("quiz_questions")
      .select("id, position, prompt, options, correct_index, explanation, source_chunk_ids, is_ai_generated")
      .eq("quiz_id", str(quiz_id))
      .order("position")
      .execute()
      .data
    ) or []

    documents = (
      self.client.table("quiz_documents")
      .select("document_id")
      .eq("quiz_id", str(quiz_id))
      .execute()
      .data
    ) or []

    return QuizOut(
      **rows[0],
      document_ids=[row["document_id"] for row in documents],
      questions=[
        {**question, "correct": question["correct_index"]}
        for question in questions
      ],
    )

  def get_with_answers(self, quiz_id: UUID) -> dict | None:
    """A quiz with its correct answers. For grading only: never return this
    to the browser before the person has submitted."""
    rows = (
      self.client.table("quizzes")
      .select("id, handover_id, title, status, question_count")
      .eq("id", str(quiz_id))
      .limit(1)
      .execute()
      .data
    )
    if not rows:
      return None
    questions = (
      self.client.table("quiz_questions")
      .select("id, position, prompt, options, correct_index, explanation")
      .eq("quiz_id", str(quiz_id))
      .order("position")
      .execute()
      .data
    ) or []
    return {**rows[0], "questions": questions}

  def save_attempt(
    self, *, quiz_id: UUID, user_id: str, answers: list[dict], score: int, total: int
  ) -> dict:
    """Store one graded attempt. The service role writes it; people can only read their own."""
    rows = (
      self.client.table("quiz_attempts")
      .insert(
        {
          "quiz_id": str(quiz_id),
          "user_id": str(user_id),
          "answers": answers,
          "score": score,
          "total": total,
        }
      )
      .execute()
      .data
    )
    return rows[0]

  def list_attempts(self, quiz_id: UUID, user_id: str) -> list[dict]:
    """The person's own past attempts at one quiz, newest first."""
    return (
      self.client.table("quiz_attempts")
      .select("id, score, total, completed_at")
      .eq("quiz_id", str(quiz_id))
      .eq("user_id", str(user_id))
      .order("completed_at", desc=True)
      .execute()
      .data
    ) or []

  def recent_assessment_results(self, quiz_id: UUID) -> list[dict]:
    rows = (
      self.client.table("quiz_attempts")
      .select("id, user_id, score, total, completed_at")
      .eq("quiz_id", str(quiz_id))
      .order("completed_at", desc=True)
      .limit(50)
      .execute()
      .data
    ) or []
    if not rows:
      return []

    profiles = (
      self.client.table("profiles")
      .select("id, full_name, email")
      .in_("id", sorted({row["user_id"] for row in rows}))
      .execute()
      .data
    ) or []
    names = {row["id"]: row["full_name"] or row["email"] for row in profiles}
    return [
      {**row, "participant": names.get(row["user_id"]) or row["user_id"]}
      for row in rows
    ]
