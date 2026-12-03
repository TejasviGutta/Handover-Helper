"""HTTP endpoints for quizzes.

Register in main.py:
  from app.routers import quizzes
  app.include_router(quizzes.router)

Endpoints:
  POST /quizzes/generate   generate questions (not saved)
  POST /quizzes            save a new quiz
  GET  /quizzes            list a handover's quizzes (is_mine marks the user's own)
  GET  /quizzes/{quiz_id}  load a quiz for editing
  PUT  /quizzes/{quiz_id}  replace a quiz (title, settings, questions)
  GET  /quizzes/{quiz_id}/take      questions without answers, to take a published quiz
  POST /quizzes/{quiz_id}/attempts  submit answers; the server grades and saves them
  GET  /quizzes/{quiz_id}/attempts  the signed-in person's own past attempts

Quiz authoring and results review require an admin or manager with write
access to the handover. Learners can take published quizzes on their handovers.
"""

import logging
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import CurrentUser, get_current_user, require_roles
from app.permissions import handover_access, require_write_access
from app.schemas import Role
from app.quiz.context import DocumentAccessError, SupabaseContextSource
from app.quiz.generator import NoContextError, QuizGenerationError, QuizGenerator
from app.quiz.repository import QuizRepository
from app.quiz.schemas import (
  GenerateQuizRequest,
  GenerateQuizResponse,
  AttemptResult,
  AttemptSubmit,
  AttemptSummary,
  AssessmentResult,
  QuizCreate,
  QuizOut,
  QuizSave,
  QuizSummary,
  TakeQuestion,
  TakeQuiz,
)
from app.quiz.grading import UnknownQuestionError, grade, percent_of

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/quizzes", tags=["quizzes"])
QUIZ_AUTHOR_ROLES = (Role.admin, Role.manager)
QuizAuthor = Annotated[CurrentUser, Depends(require_roles(*QUIZ_AUTHOR_ROLES))]


def get_db() -> Any:
  # Imported lazily so tests can override this without real credentials.
  from app.supabase_client import supabase_admin

  return supabase_admin


def get_quiz_generator(db: Any = Depends(get_db)) -> QuizGenerator:
  from app.quiz.llm_client import OllamaQuizLLM

  # Quiz-specific LLM client (model, context size and JSON output are tuned
  # for quizzes); the shared app.ai.llm module is left unchanged.
  # TODO: pass the team's PII redaction function as `redact=` once available,
  # so generated questions are checked again before being returned.
  return QuizGenerator(context_source=SupabaseContextSource(db), llm=OllamaQuizLLM())


def get_quiz_repository(db: Any = Depends(get_db)) -> QuizRepository:
  return QuizRepository(db)


@router.post("/generate", response_model=GenerateQuizResponse)
def generate_quiz(
  request: GenerateQuizRequest,
  user: QuizAuthor,
  generator: QuizGenerator = Depends(get_quiz_generator),
) -> GenerateQuizResponse:
  # The service role client bypasses RLS, so check access here.
  # handover_access raises 404 (not 403) so callers can't probe which handovers exist.
  require_write_access(handover_access(request.handover_id, user), user)

  try:
    return generator.generate(request)
  except DocumentAccessError:
    raise HTTPException(
      422,
      detail="Some selected documents are unavailable or not redacted yet.",
    )
  except NoContextError:
    raise HTTPException(
      422,
      detail="The selected documents have no text to build questions from.",
    )
  except QuizGenerationError:
    raise HTTPException(
      status.HTTP_502_BAD_GATEWAY,
      detail="Could not generate questions. Please try again.",
    )
  except Exception as exc:
    # Log the type only; exception messages may contain document text.
    logger.error("quiz generation failed unexpectedly: %s", type(exc).__name__)
    raise HTTPException(
      status.HTTP_500_INTERNAL_SERVER_ERROR,
      detail="Something went wrong while generating the quiz.",
    )


# ---------- Saving and loading quizzes ----------

def _quiz_not_found() -> HTTPException:
  return HTTPException(status.HTTP_404_NOT_FOUND, detail="Quiz not found.")


def _bad_documents() -> HTTPException:
  return HTTPException(422, detail="Some selected documents do not belong to this handover.")


def _load_accessible_quiz(
  repo: QuizRepository, quiz_id: UUID, user: CurrentUser, write: bool = False
) -> dict:
  """Return {id, handover_id, owner_id} if the user may access the quiz's handover.

  Missing quiz or no handover access: 404. Read-only user on a write: 403.
  """
  info = repo.get_access_info(quiz_id)
  if info is None:
    raise _quiz_not_found()
  try:
    handover = handover_access(UUID(str(info["handover_id"])), user)
  except HTTPException as exc:
    if exc.status_code == status.HTTP_404_NOT_FOUND:
      raise _quiz_not_found()
    raise
  if write:
    require_write_access(handover, user)
  return info


def _save_or_500(repo: QuizRepository, **kwargs) -> UUID:
  try:
    return repo.save(**kwargs)
  except Exception as exc:
    # Log the type only; messages may contain quiz content.
    logger.error("quiz save failed: %s", type(exc).__name__)
    raise HTTPException(
      status.HTTP_500_INTERNAL_SERVER_ERROR,
      detail="The quiz could not be saved. Please try again.",
    )


@router.post("", response_model=QuizOut, status_code=status.HTTP_201_CREATED)
def create_quiz(
  body: QuizCreate,
  user: QuizAuthor,
  repo: QuizRepository = Depends(get_quiz_repository),
) -> QuizOut:
  handover = handover_access(body.handover_id, user)
  require_write_access(handover, user)
  if not repo.documents_belong_to_handover(body.handover_id, body.document_ids):
    raise _bad_documents()

  quiz_id = _save_or_500(
    repo, quiz_id=None, handover_id=body.handover_id, owner_id=user.id, data=body
  )
  logger.info("quiz created: questions=%d", len(body.questions))
  return repo.get(quiz_id)


@router.get("", response_model=list[QuizSummary])
def list_quizzes(
  handover_id: UUID,
  user: CurrentUser = Depends(get_current_user),
  repo: QuizRepository = Depends(get_quiz_repository),
) -> list[QuizSummary]:
  handover = handover_access(handover_id, user)
  published_only = user.role not in QUIZ_AUTHOR_ROLES or handover["member_role"] == "viewer"
  quizzes = repo.list_for_handover(handover_id, user.id, published_only=published_only)
  logger.info("quizzes listed: count=%d", len(quizzes))
  return quizzes


@router.get("/{quiz_id}", response_model=QuizOut)
def get_quiz(
  quiz_id: UUID,
  user: QuizAuthor,
  repo: QuizRepository = Depends(get_quiz_repository),
) -> QuizOut:
  _load_accessible_quiz(repo, quiz_id, user, write=True)
  quiz = repo.get(quiz_id)
  if quiz is None:
    raise _quiz_not_found()
  return quiz


@router.put("/{quiz_id}", response_model=QuizOut)
def update_quiz(
  quiz_id: UUID,
  body: QuizSave,
  user: QuizAuthor,
  repo: QuizRepository = Depends(get_quiz_repository),
) -> QuizOut:
  info = _load_accessible_quiz(repo, quiz_id, user, write=True)
  handover_id = info["handover_id"]
  if not repo.documents_belong_to_handover(handover_id, body.document_ids):
    raise _bad_documents()

  _save_or_500(
    repo, quiz_id=quiz_id, handover_id=handover_id, owner_id=info["owner_id"], data=body
  )
  logger.info("quiz updated: questions=%d", len(body.questions))
  return repo.get(quiz_id)

# ---------- Taking and grading quizzes ----------


def _load_published_quiz(repo: QuizRepository, quiz_id: UUID, user: CurrentUser) -> dict:
  """The quiz with its answers, if the user may see its handover and it is published."""
  _load_accessible_quiz(repo, quiz_id, user)
  quiz = repo.get_with_answers(quiz_id)
  if quiz is None:
    raise _quiz_not_found()
  if quiz["status"] != "published":
    raise HTTPException(status.HTTP_409_CONFLICT, detail="This quiz is not published yet.")
  return quiz


@router.get("/{quiz_id}/take", response_model=TakeQuiz)
def take_quiz(
  quiz_id: UUID,
  user: CurrentUser = Depends(get_current_user),
  repo: QuizRepository = Depends(get_quiz_repository),
) -> TakeQuiz:
  quiz = _load_published_quiz(repo, quiz_id, user)
  # Only the fields the person needs to answer. Correct answers stay on the server.
  return TakeQuiz(
    id=quiz["id"],
    handover_id=quiz["handover_id"],
    title=quiz["title"],
    question_count=len(quiz["questions"]),
    questions=[
      TakeQuestion(
        id=question["id"],
        position=question["position"],
        prompt=question["prompt"],
        options=question["options"],
      )
      for question in quiz["questions"]
    ],
  )


@router.post("/{quiz_id}/attempts", response_model=AttemptResult, status_code=status.HTTP_201_CREATED)
def submit_attempt(
  quiz_id: UUID,
  body: AttemptSubmit,
  user: CurrentUser = Depends(get_current_user),
  repo: QuizRepository = Depends(get_quiz_repository),
) -> AttemptResult:
  quiz = _load_published_quiz(repo, quiz_id, user)
  if not quiz["questions"]:
    raise HTTPException(422, detail="This quiz has no questions.")

  try:
    score, total, results = grade(quiz["questions"], body.answers)
  except UnknownQuestionError:
    raise HTTPException(422, detail="Some answers do not belong to this quiz.")

  try:
    saved = repo.save_attempt(
      quiz_id=quiz_id,
      user_id=user.id,
      answers=[answer.model_dump(mode="json") for answer in body.answers],
      score=score,
      total=total,
    )
  except Exception as exc:
    # Log the type only; messages may contain quiz content.
    logger.error("quiz attempt save failed: %s", type(exc).__name__)
    raise HTTPException(
      status.HTTP_500_INTERNAL_SERVER_ERROR,
      detail="Your answers could not be saved. Please try again.",
    )

  logger.info("quiz attempt graded: score=%d total=%d", score, total)
  return AttemptResult(
    attempt_id=saved["id"],
    quiz_id=quiz_id,
    score=score,
    total=total,
    percent=percent_of(score, total),
    completed_at=saved["completed_at"],
    results=results,
  )


@router.get("/{quiz_id}/attempts", response_model=list[AttemptSummary])
def list_attempts(
  quiz_id: UUID,
  user: CurrentUser = Depends(get_current_user),
  repo: QuizRepository = Depends(get_quiz_repository),
) -> list[AttemptSummary]:
  info = _load_accessible_quiz(repo, quiz_id, user)
  if info["status"] != "published":
    raise _quiz_not_found()
  return [
    AttemptSummary(
      id=row["id"],
      score=row["score"],
      total=row["total"],
      percent=percent_of(row["score"], row["total"]),
      completed_at=row["completed_at"],
    )
    for row in repo.list_attempts(quiz_id, user.id)
  ]


@router.get("/{quiz_id}/results", response_model=list[AssessmentResult])
def assessment_results(
  quiz_id: UUID,
  user: QuizAuthor,
  repo: QuizRepository = Depends(get_quiz_repository),
) -> list[AssessmentResult]:
  _load_accessible_quiz(repo, quiz_id, user, write=True)
  return [
    AssessmentResult(**row, percent=percent_of(row["score"], row["total"]))
    for row in repo.recent_assessment_results(quiz_id)
  ]
