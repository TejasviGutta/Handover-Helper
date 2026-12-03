"""Focused coverage for guide evidence, output, job ownership and downloads."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pymupdf
import pytest

from app.auth import get_current_user
from app.guide_context import GuideUnavailable, collect_context
from app.guide_generation import Assignment, Excerpt, Plan, Priority, generate_guide, qwen_plan
from app.guide_pdf import render_pdf
from app.routers import guide_generation as routes
from app.schemas import Role
from tests import fake_access
from tests.fake_db import FakeDB, FakeQuery

HANDOVER = "00000000-0000-0000-0000-0000000000aa"
OTHER = "00000000-0000-0000-0000-0000000000bb"
ADMIN = fake_access.make_user("owner", role=Role.admin)
SECOND_ADMIN = fake_access.make_user("other", role=Role.admin)
DEPARTING = fake_access.make_user("departing", fake_access.DEPARTING_EMAIL)
INCOMING = fake_access.make_user("incoming", fake_access.INCOMING_EMAIL)
OUTSIDER = fake_access.make_user("outsider")
PATH = f"/handovers/{HANDOVER}/guide-generation"


class PagedQuery(FakeQuery):
    def range(self, start, end):
        self.rows = self.rows[start:end + 1]
        return self


class GuideDB(FakeDB):
    def table(self, name):
        return PagedQuery(self.tables.get(name, []))


@pytest.fixture
def db(monkeypatch):
    database = GuideDB(
        handovers=[
            {"id": HANDOVER, "project_name": "Test Project", "status": "active"},
            {"id": OTHER, "project_name": "Other Project", "status": "active"},
        ],
        documents=[
            {"id": str(index).zfill(2), "handover_id": HANDOVER, "status": "redacted",
             "original_name": f"Document {index}.txt", "redacted_text": f"Deploy with procedure {index}."}
            for index in range(21)
        ] + [{
            "id": "private", "handover_id": OTHER, "status": "redacted",
            "original_name": "Wrong handover", "redacted_text": "Other project evidence",
        }],
        knowledge_gaps=[
            {"id": "a", "handover_id": HANDOVER, "status": "answered",
             "question": "Who reviews releases?", "answer": "The release team."},
            {"id": "b", "handover_id": HANDOVER, "status": "open", "question": "Who owns backups?"},
        ],
        decisions=[{"id": "a", "handover_id": HANDOVER, "title": "Keep the schedule", "decision_date": "2026-12-01"}],
        contacts=[{"id": "a", "handover_id": HANDOVER, "role": "Support",
                   "email": "private@example.com", "name": "Private Name", "responsibility": "Triage tickets"}],
        handover_checklist_items=[{"id": "a", "handover_id": HANDOVER, "title": "Confirm timeline", "is_done": False}],
    )
    monkeypatch.setattr("app.guide_context.redact_sensitive_text", lambda value: value)
    monkeypatch.setattr(routes, "supabase_admin", database)
    return database


@pytest.fixture(autouse=True)
def permissions(monkeypatch):
    fake_access.install(monkeypatch, [fake_access.handover(HANDOVER), fake_access.handover(OTHER)])
    monkeypatch.setattr(routes, "_jobs", {})


def client_for(user):
    app = FastAPI()
    app.include_router(routes.router)
    if user:
        app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def plan_batch(batch):
    return Plan(
        sections=[Assignment(id=item.id, section="Standard operating procedures") for item in batch],
        priorities=[Priority(id=batch[0].id, action="walkthrough")],
    )


def test_context_is_scoped_paginates_and_preserves_human_answers(db):
    events = []
    context = collect_context(db, HANDOVER, lambda *event: events.append(event))
    assert len(context.documents) == 21 and events[0][0] == 25 and events[1][0] == 40
    assert "Human-provided answer: The release team." in context.facts["Resolved knowledge gaps"][0]
    assert "Who owns backups?" in context.facts["Outstanding knowledge gaps"][0]
    assert "Other project" not in repr(context)
    assert "private@example.com" not in repr(context) and "Private Name" not in repr(context)
    guidance = generate_guide(context, lambda *_: None, plan_batch)
    assert all(f"Deploy with procedure {index}." in guidance.editor_text() for index in range(21))
    assert "AI recommendation:" in guidance.editor_text()
    assert "Not documented" in guidance.editor_text()


def test_redaction_removes_credentials_and_pii_before_model_or_pdf():
    database = GuideDB(
        handovers=[{"id": HANDOVER, "project_name": "Operations"}],
        documents=[{"id": "d", "handover_id": HANDOVER, "status": "redacted", "original_name": "Notes",
                    "redacted_text": "Contact jane.doe@example.org\npassword=example-secret\nUse the queue."}],
    )
    output = generate_guide(collect_context(database, HANDOVER, lambda *_: None), lambda *_: None, plan_batch)
    assert "jane.doe@example.org" not in output.editor_text()
    assert "example-secret" not in output.editor_text()
    assert "Use the queue." in output.editor_text()


def test_empty_handover_and_invalid_refs_fail_without_guessing(db):
    db.tables["documents"] = [row for row in db.tables["documents"] if row["handover_id"] == HANDOVER]
    with pytest.raises(GuideUnavailable, match="No usable"):
        collect_context(db, OTHER, lambda *_: None)
    context = collect_context(db, HANDOVER, lambda *_: None)
    with pytest.raises(GuideUnavailable, match="invalid source reference"):
        generate_guide(context, lambda *_: None, lambda _: Plan(
            sections=[Assignment(id="missing", section="Executive summary")], priorities=[],
        ))


@pytest.mark.parametrize(("status", "message"), [
    (500, "Check the model runner"),
    (404, "configured Ollama model is unavailable"),
    (200, "invalid guide plan"),
])
def test_ollama_failures_are_clear_and_do_not_echo_evidence(monkeypatch, status, message):
    request = httpx.Request("POST", "http://localhost/api/chat")
    monkeypatch.setattr(httpx, "post", lambda *_args, **_kwargs: httpx.Response(
        status, request=request, json={"message": {"content": "private model output"}},
    ))
    with pytest.raises(GuideUnavailable, match=message) as caught:
        qwen_plan([Excerpt("D1.1", "D1", "private document")])
    assert "private" not in str(caught.value)


def test_ollama_timeout_has_actionable_message(monkeypatch):
    def timeout(*_args, **_kwargs):
        raise httpx.ReadTimeout("private exception")
    monkeypatch.setattr(httpx, "post", timeout)
    with pytest.raises(GuideUnavailable, match="timed out"):
        qwen_plan([Excerpt("D1.1", "D1", "private document")])


@pytest.mark.parametrize(("user", "expected"), [(None, 401), (INCOMING, 403), (OUTSIDER, 404)])
def test_generation_requires_existing_editor_access(user, expected):
    assert client_for(user).post(PATH, json={}).status_code == expected


@pytest.mark.parametrize("user", [ADMIN, DEPARTING])
def test_job_progress_and_pdf_download_preserve_saved_guide(db, monkeypatch, user):
    original = {"handover_id": HANDOVER, "content": "Keep this guide", "status": "draft"}
    db.tables["handover_guides"] = [original]
    observed = []

    def run(context, progress):
        def capture(percent, stage):
            progress(percent, stage)
            observed.append(routes._jobs[(user.id, HANDOVER)].snapshot())
        return generate_guide(context, capture, plan_batch)

    monkeypatch.setattr(routes, "generate_guide", run)
    client = client_for(user)
    started = client.post(PATH, json={}).json()
    assert started["percent"] == 0 and started["state"] == "running"
    job = client.get(PATH).json()
    assert job["percent"] == 100 and job["state"] == "ready"
    assert 85 in [event["percent"] for event in observed]
    resource = f"{PATH}/{job['id']}/pdf"
    pdf = client.get(resource)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert client.get(resource).content == pdf.content
    assert "Test_Project_Handover_Guide.pdf" in pdf.headers["content-disposition"]
    with pymupdf.open(stream=pdf.content) as document:
        cover = document[0].get_text()
        content = "".join(page.get_text() for page in document[1:])
        assert "AI-generated draft" in cover
        assert "Human-provided answer:" in content and "Source references" in content
    assert client_for(INCOMING).get(resource).status_code == 403
    assert client_for(SECOND_ADMIN).get(resource).status_code == 404
    assert client.get(resource.replace(HANDOVER, OTHER)).status_code == 404
    assert db.tables["handover_guides"] == [original]


def test_duplicate_running_job_and_render_failure_allow_explicit_retry(db, monkeypatch):
    monkeypatch.setattr(routes, "generate_guide", lambda context, progress: generate_guide(context, progress, plan_batch))

    def broken_renderer(_):
        raise RuntimeError("private evidence")
    monkeypatch.setattr(routes, "render_pdf", broken_renderer)

    first = routes.GuideJob()
    routes._jobs[(ADMIN.id, HANDOVER)] = first
    client = client_for(ADMIN)
    assert client.post(PATH, json={"replace_job_id": str(first.id)}).json()["id"] == str(first.id)
    routes._generate(first, HANDOVER, ADMIN)
    failed = client.get(PATH).json()
    assert failed["state"] == "failed" and failed["percent"] == 95
    assert failed["error"] == "The PDF could not be rendered. Try generating again."
    assert client.get(f"{PATH}/{first.id}/pdf").status_code == 409
    monkeypatch.setattr(routes, "render_pdf", render_pdf)
    retried = client.post(PATH, json={"replace_job_id": str(first.id)}).json()
    assert retried["id"] != str(first.id)
    assert client.post(PATH, json={"replace_job_id": str(first.id)}).json()["id"] == retried["id"]
    assert client.get(PATH).json()["state"] == "ready"
    routes._jobs[(ADMIN.id, HANDOVER)].finished -= routes.ARTIFACT_TTL + 1
    assert client.get(f"{PATH}/{retried['id']}/pdf").status_code == 404


def test_approved_export_requires_approved_revision(db, monkeypatch):
    state = {"status": "in_review", "content": "A manual guide"}
    monkeypatch.setattr(routes, "get_saved_guide", lambda _: state)
    monkeypatch.setattr(routes, "redact_sensitive_text", lambda value: value)
    monkeypatch.setattr("app.guide_pdf.redact_sensitive_text", lambda value: value)
    client = client_for(INCOMING)
    resource = f"/handovers/{HANDOVER}/guide/approved.pdf"
    assert client.get(resource).status_code == 409
    state["status"] = "approved"
    response = client.get(resource)
    assert response.status_code == 200 and "Approved.pdf" in response.headers["content-disposition"]
    with pymupdf.open(stream=response.content) as document:
        assert "Approved guide" in document[0].get_text()
        assert "A manual guide" in document[1].get_text()
