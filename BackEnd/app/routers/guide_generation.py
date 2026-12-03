"""In-process AI guide jobs and authenticated PDF download routes."""
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response
from pydantic import BaseModel, ConfigDict

from app.files.redact import redact_sensitive_text
from app.guide_context import GuideUnavailable, collect_context
from app.guide_generation import generate_guide
from app.guide_pdf import approved_document, filename, render_pdf
from app.permissions import Handover, User, handover_access
from app.routers.handover_workflow import get_saved_guide, require_guide_editor
from app.supabase_client import supabase_admin

router = APIRouter(prefix="/handovers/{handover_id}", tags=["handover guides"])
JOB_TIMEOUT = 20 * 60
ARTIFACT_TTL = 30 * 60
MAX_RUNNING = 2
MAX_TRACKED = 24


class StartGuide(BaseModel):
    model_config = ConfigDict(extra="forbid")
    replace_job_id: UUID | None = None


@dataclass
class GuideJob:
    id: UUID = field(default_factory=uuid4)
    started: float = field(default_factory=monotonic)
    finished: float | None = None
    percent: int = 0
    stage: str = "Starting generation"
    state: str = "running"
    filename: str | None = None
    error: str | None = None
    content: str = ""
    pdf: bytes = b""

    def snapshot(self) -> dict:
        return {
            "id": self.id, "percent": self.percent, "stage": self.stage, "state": self.state,
            "filename": self.filename, "error": self.error,
        }


_jobs: dict[tuple[str, str], GuideJob] = {}
_lock = Lock()


def _prune() -> None:
    expired = [
        key for key, job in _jobs.items()
        if job.finished is not None and monotonic() - job.finished >= ARTIFACT_TTL
    ]
    for key in expired:
        del _jobs[key]


def _generate(job: GuideJob, handover_id: str, user) -> None:
    def progress(percent: int, stage: str) -> None:
        if monotonic() - job.started >= JOB_TIMEOUT:
            raise GuideUnavailable("Guide generation exceeded its time limit. Try again.")
        with _lock:
            job.percent, job.stage = percent, stage

    try:
        require_guide_editor(handover_access(UUID(handover_id), user), user)
        progress(10, "Loading project information")
        context = collect_context(supabase_admin, handover_id, progress)
        guide = generate_guide(context, progress)
        progress(95, "Rendering the PDF")
        try:
            pdf = render_pdf(guide)
        except Exception as error:
            raise GuideUnavailable("The PDF could not be rendered. Try generating again.") from error
        content = guide.editor_text()
        with _lock:
            if monotonic() - job.started >= JOB_TIMEOUT:
                raise GuideUnavailable("Guide generation exceeded its time limit. Try again.")
            job.pdf, job.content = pdf, content
            job.filename = filename(guide.project)
            job.percent, job.stage, job.state = 100, "PDF ready to download", "ready"
            job.finished = monotonic()
    except Exception as error:
        if isinstance(error, GuideUnavailable):
            message = str(error)
        elif isinstance(error, HTTPException):
            message = "Guide access changed. Reload the handover and try again."
        else:
            message = "The handover evidence could not be prepared. Try again."
        with _lock:
            job.error, job.stage, job.state = message, "Generation failed", "failed"
            job.finished = monotonic()


@router.post("/guide-generation", status_code=202)
def start_guide(body: StartGuide, handover: Handover, user: User, tasks: BackgroundTasks):
    require_guide_editor(handover, user)
    key = (user.id, handover["id"])
    with _lock:
        _prune()
        current = _jobs.get(key)
        if current and (current.state == "running" or current.id != body.replace_job_id):
            return current.snapshot()
        if sum(job.state == "running" for job in _jobs.values()) >= MAX_RUNNING:
            raise HTTPException(503, "Guide generation is busy. Try again shortly.")
        if current is None and len(_jobs) >= MAX_TRACKED:
            raise HTTPException(503, "Guide storage is temporarily full. Try again after earlier downloads expire.")
        job = _jobs[key] = GuideJob()
        tasks.add_task(_generate, job, handover["id"], user)
        return job.snapshot()


@router.get("/guide-generation")
def current_guide(handover: Handover, user: User):
    require_guide_editor(handover, user)
    with _lock:
        _prune()
        job = _jobs.get((user.id, handover["id"]))
        return job.snapshot() if job else None


def _completed_job(job_id: UUID, handover: dict, user) -> GuideJob:
    require_guide_editor(handover, user)
    with _lock:
        _prune()
        job = _jobs.get((user.id, handover["id"]))
        if job is None or job.id != job_id:
            raise HTTPException(404, "This guide download is unavailable or expired. Generate it again.")
        if job.state != "ready":
            raise HTTPException(409, "This guide is not ready to download.")
        return job


def pdf_response(pdf: bytes, name: str) -> Response:
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "Cache-Control": "private, no-store",
    })


@router.get("/guide-generation/{job_id}/pdf")
def download_draft(job_id: UUID, handover: Handover, user: User):
    job = _completed_job(job_id, handover, user)
    return pdf_response(job.pdf, job.filename)


@router.get("/guide-generation/{job_id}/content")
def draft_content(job_id: UUID, handover: Handover, user: User):
    return {"content": _completed_job(job_id, handover, user).content}


@router.get("/guide/approved.pdf")
def download_approved(handover: Handover):
    guide = get_saved_guide(handover["id"])
    if guide["status"] != "approved":
        raise HTTPException(409, "Only an approved guide can be exported as final.")
    try:
        rows = (
            supabase_admin.table("handovers").select("project_name")
            .eq("id", handover["id"]).limit(1).execute().data
        )
        if not rows:
            raise HTTPException(404, "Handover not found.")
        project = redact_sensitive_text(rows[0]["project_name"] or "Untitled handover")
        document = approved_document(project, guide["content"])
        return pdf_response(render_pdf(document), filename(project, approved=True))
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(503, "The approved guide PDF could not be rendered. Try again.") from error
