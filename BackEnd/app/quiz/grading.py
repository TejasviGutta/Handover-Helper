"""Grades a quiz attempt on the server.

The browser only sends which option was picked for each question. The correct
answers never leave the server until after the attempt is saved, so the score
cannot be faked by editing the page.
"""

from app.quiz.schemas import AnswerIn


class UnknownQuestionError(Exception):
  """An answer pointed at a question that is not in this quiz."""


def percent_of(score: int, total: int) -> int:
  return round(score * 100 / total) if total else 0


def grade(questions: list[dict], answers: list[AnswerIn]) -> tuple[int, int, list[dict]]:
  """Returns (score, total, results).

  questions: saved rows with id, position, correct_index and explanation.
  Questions that got no answer count as wrong. Every question in the quiz
  appears in the results, in quiz order.
  """
  known = {str(question["id"]) for question in questions}
  chosen: dict[str, int] = {}
  for answer in answers:
    key = str(answer.question_id)
    if key not in known:
      raise UnknownQuestionError(key)
    chosen[key] = answer.selected_index

  results = []
  score = 0
  for question in sorted(questions, key=lambda row: row["position"]):
    key = str(question["id"])
    selected = chosen.get(key)
    is_correct = selected == question["correct_index"]
    score += is_correct
    results.append(
      {
        "question_id": question["id"],
        "selected_index": selected,
        "correct_index": question["correct_index"],
        "is_correct": is_correct,
        "explanation": question.get("explanation"),
      }
    )
  return score, len(questions), results