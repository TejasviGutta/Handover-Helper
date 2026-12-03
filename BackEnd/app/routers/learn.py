"""Authenticated Learn API. Never return redacted_text or raw file bytes."""

import logging
import re
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from app.ai.learn_answer import LearnAnswer, answer_with_context
from app.ai.redacted_vector import is_document_indexed, search_redacted_document
from app.auth import get_current_user
from app.documents.indexing import index_document_from_supabase
from app.files.downloads import access_reason, get_document
from app.files.storage import get_client
from app.files.redact import redact_text
from app.permissions import accessible_handover_ids, handover_access, require_write_access
from app.gaps.service import TABLE, normalize_question, record_gap
from app.gaps.schemas import QUESTION_MAX_LENGTH

logger = logging.getLogger(__name__)

class LearnRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(422, "Invalid Learn request.") from None

        return handle


router = APIRouter(prefix="/learn", tags=["Learn"], route_class=LearnRoute)


class AskRequest(BaseModel):
    document_id: UUID
    question: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=3, ge=1, le=5)


class ConversationRequest(BaseModel):
    document_id: UUID


class MemoryAskRequest(AskRequest):
    request_id: UUID


def _safe_chat_text(text: str) -> str:
    """Redact PII and common credential forms; never return original on failure.

    Collapse all entity labels because numbering is local to a redaction call and
    must not be confused with labels in other messages or document excerpts.
    """
    text = re.sub(
        r"""(?im)\b(password|passphrase|passwd|(?:client[_ -]?)?secret|api[_ -]?key|(?:access[_ -]?|refresh[_ -]?)?token|authorization|connection[_ -]?string)["']?\s*(?:[:=]|\bis\b)\s*[^\r\n]+""",
        r'\1=[SECRET]', text,
    )
    text = re.sub(r'(?s)-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|$)', '[SECRET]', text)
    text = re.sub(r'\b(?:gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{16,}|AKIA[A-Z0-9]{16})\b', '[SECRET]', text)
    text = re.sub(r'(?i)\bBearer\s+\S+', 'Bearer [SECRET]', text)
    text = re.sub(r'\b(?:sk-[A-Za-z0-9_-]{12,}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b', '[SECRET]', text)
    safe, _ = redact_text(text)
    return re.sub(r'\[([A-Z_]+)_\d+\]', '[REDACTED]', safe)


def _handover(document, user):
    if document.get("handover_id"):
        try:
            return handover_access(UUID(str(document["handover_id"])), user)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
    return None


def _human_evidence(handover, question, query):
    if not handover:
        return []

    def answered():
        return (get_client().table(TABLE).select("id,question,answer")
                .eq("handover_id", handover["id"]).eq("status", "answered"))

    exact = answered().eq("normalized_question", normalize_question(question)).limit(1).execute().data
    words = [word for word in re.findall(r"[a-z0-9]{3,}", query.lower())
             if word not in {"what", "which", "where", "when", "why", "how", "the", "and", "does",
                             "should", "can", "for", "are", "was", "with", "who", "that", "this"}]
    terms = list(dict.fromkeys(words))[:10]
    rows = exact or []
    if not rows and terms:
        rows = (answered().text_search("question", " | ".join(terms), {"config": "simple"})
                .order("answered_at", desc=True).limit(20).execute().data or [])
        rows.sort(key=lambda row: len(set(terms).intersection(re.findall(r"\w+", row["question"].lower()))), reverse=True)
    evidence = []
    for index, row in enumerate(rows[:3], 1):
        safe_answer = _safe_chat_text(row["answer"])
        evidence.append({
            "location": f"Human answer {index}",
            "filename": "Answered knowledge gap",
            "text": _safe_chat_text(row["question"])[:200] + " / " + safe_answer[:380],
            "exact_answer": safe_answer if exact else None,
        })
    return evidence


def _grounded_answer(handover, question, query, chunks, history=None):
    human = _human_evidence(handover, question, query)
    if human and human[0]["exact_answer"]:
        return LearnAnswer("answered", human[0]["exact_answer"]), human[:1]
    evidence = chunks + human
    return answer_with_context(question, evidence, history), evidence


def _recordable(handover, user, question):
    if not handover or len(normalize_question(question)) > QUESTION_MAX_LENGTH:
        return False
    try:
        require_write_access(handover, user)
    except HTTPException as exc:
        if exc.status_code == 403:
            return False
        raise
    return True


def _conversation(conversation_id: UUID, document_id: UUID, user):
    document = _authorized_document(document_id, user)
    try:
        rows = (get_client().table('learn_conversations').select('id,owner_id,document_id,title,created_at,updated_at')
                .eq('id', str(conversation_id)).eq('owner_id', str(user.id))
                .eq('document_id', str(document_id)).limit(1).execute().data or [])
    except Exception as error:
        raise HTTPException(503, 'Unable to load conversation.') from error
    if not rows:
        raise HTTPException(404, 'Conversation not found.')
    return document


def _messages(conversation_id: UUID, request_id=None, limit=None):
    query = get_client().table('learn_messages').select('id,role,content,sources,request_id,created_at').eq('conversation_id', str(conversation_id))
    if request_id:
        query = query.eq('request_id', str(request_id))
    if limit:
        return list(reversed(query.order('id', desc=True).limit(limit).execute().data or []))
    return query.order('id').execute().data or []


@router.get('/conversations')
def list_conversations(document_id: UUID, user=Depends(get_current_user)):
    _authorized_document(document_id, user)
    try:
        rows = (get_client().table('learn_conversations').select('id,document_id,title,created_at,updated_at')
                .eq('owner_id', str(user.id)).eq('document_id', str(document_id))
                .order('updated_at', desc=True).execute().data or [])
        return {'conversations': rows}
    except Exception as error:
        if getattr(error, "code", None) in {"42P01", "PGRST205"}:
            return {"conversations": [], "memory_available": False}
        raise HTTPException(503, 'Unable to load conversations.') from error


@router.post('/conversations', status_code=201)
def create_conversation(request: ConversationRequest, user=Depends(get_current_user)):
    _authorized_document(request.document_id, user)
    try:
        rows = get_client().table('learn_conversations').insert({
            'owner_id': str(user.id), 'document_id': str(request.document_id), 'title': 'New conversation'
        }).execute().data or []
        if not rows: raise RuntimeError('No conversation returned')
        return {'conversation': rows[0]}
    except Exception as error:
        raise HTTPException(503, 'Unable to create conversation.') from error


@router.get('/conversations/{conversation_id}/messages')
def conversation_messages(conversation_id: UUID, document_id: UUID, user=Depends(get_current_user)):
    _conversation(conversation_id, document_id, user)
    try:
        return {'messages': _messages(conversation_id)}
    except Exception as error:
        raise HTTPException(503, 'Unable to load messages.') from error


@router.post('/conversations/{conversation_id}/ask')
async def ask_conversation(conversation_id: UUID, request: MemoryAskRequest, user=Depends(get_current_user)):
    document = await run_in_threadpool(_conversation, conversation_id, request.document_id, user)
    if not request.question.strip():
        raise HTTPException(422, "Enter a question.")
    try:
        safe_question = await run_in_threadpool(_safe_chat_text, request.question.strip())
        existing = await run_in_threadpool(_messages, conversation_id, request.request_id)
        if existing:
            if len(existing) != 2: raise RuntimeError('Incomplete exchange')
            if existing[0]["content"] != safe_question:
                raise HTTPException(409, "That retry belongs to a different question. Send again to start a new exchange.")
            return {'messages': existing}
        if not safe_question.strip(): raise ValueError('Empty question')
        history = await run_in_threadpool(_messages, conversation_id, None, 6)
    except HTTPException:
        raise
    except Exception as error:
        logger.warning('Learn history or redaction unavailable')
        raise HTTPException(503, 'Unable to prepare conversation safely. Please retry.') from error
    try:
        previous_questions = [item["content"][:280] for item in history if item["role"] == "user"]
        query = "\n".join([safe_question, *previous_questions[-2:]])
        chunks = await run_in_threadpool(search_redacted_document, query, str(request.document_id), request.top_k)
    except Exception as error:
        raise HTTPException(503, 'Document search is temporarily unavailable.') from error
    if not chunks:
        raise HTTPException(409, 'Document has not been indexed. Retry indexing first.')
    try:
        handover = await run_in_threadpool(_handover, document, user)
        response, chunks = await run_in_threadpool(_grounded_answer, handover, safe_question, query, chunks, history)
        answer = response.answer
        safe_answer = await run_in_threadpool(_safe_chat_text, answer)
        if not safe_answer.strip() or len(safe_answer) > 20000: raise ValueError('Invalid answer')
    except Exception as error:
        logger.warning('Learn model or redaction unavailable (%s)', type(error).__name__)
        raise HTTPException(503, 'The answer could not be generated. No exchange was saved.') from error
    sources = [{"filename": c.get("filename", "Document"), "location": c["location"]} for c in chunks] if response.status == "answered" else []
    claim = None
    if response.status == "insufficient_information" and _recordable(handover, user, safe_question):
        # The existing RPC returns the winning pair even to concurrent duplicate callers.
        claim = {"gap_claim": str(uuid4())}
        sources = [claim]
    # Recheck permission after the potentially long model call.
    current_document = await run_in_threadpool(_conversation, conversation_id, request.document_id, user)
    if handover:
        current_access = await run_in_threadpool(_handover, current_document, user)
        if not current_access or current_access["id"] != handover["id"]:
            raise HTTPException(404, "Handover no longer available.")
    try:
        result = await run_in_threadpool(lambda: get_client().rpc('save_learn_exchange', {
            'p_conversation': str(conversation_id), 'p_owner': str(user.id),
            'p_document': str(request.document_id), 'p_request': str(request.request_id),
            'p_question': safe_question, 'p_answer': safe_answer, 'p_sources': sources,
        }).execute())
        if len(result.data or []) != 2: raise RuntimeError('Incomplete save')
        messages = result.data
    except Exception as error:
        if getattr(error, 'code', None) == '42501':
            raise HTTPException(404, 'Conversation not found.') from None
        logger.warning('Learn exchange save failed')
        raise HTTPException(502, 'The save could not be confirmed. Retry to recover the exchange.') from error

    if messages[0]["content"] != safe_question:
        raise HTTPException(409, "That retry belongs to a different question. Reload the conversation to see the saved exchange.")
    if claim and messages[1].get("sources") == [claim]:
        try:
            current = await run_in_threadpool(_authorized_document, request.document_id, user)
            permitted = await run_in_threadpool(_handover, current, user)
            if permitted and permitted["id"] == handover["id"] and _recordable(permitted, user, safe_question):
                await run_in_threadpool(record_gap, get_client(), permitted["id"], safe_question, user.id)
                notice = [{"gap_recorded": True, "handover_id": str(permitted["id"])}]
                messages[1]["sources"] = notice
                await run_in_threadpool(lambda: get_client().table("learn_messages")
                    .update({"sources": notice}).eq("id", messages[1]["id"])
                    .eq("conversation_id", str(conversation_id)).execute())
        except Exception as error:
            logger.warning("Learn gap recording or receipt failed (%s)", type(error).__name__)
    # The exchange is already committed. A title failure must not turn it into a failed send.
    title = " ".join(messages[0]["content"].split())[:80]
    try:
        renamed = await run_in_threadpool(lambda: get_client().table("learn_conversations")
            .update({"title": title}).eq("id", str(conversation_id))
            .eq("owner_id", str(user.id)).eq("document_id", str(request.document_id))
            .eq("title", "New conversation").execute())
        if renamed.data:
            return {"messages": messages, "title": title}
    except Exception:
        logger.warning("Learn conversation title update failed")
    return {"messages": messages}


def _authorized_document(document_id: UUID, user) -> dict:
    """Use the existing team access policy; hide unauthorized document IDs."""
    try:
        document = get_document(str(document_id))
        allowed = access_reason(user, document) if document else None
    except Exception as error:
        logger.warning("Learn document authorization lookup failed")
        raise HTTPException(503, "Unable to verify document access.") from error
    if allowed is None:
        raise HTTPException(404, "Document not found.")
    if document.get("status") != "redacted":
        raise HTTPException(409, "Document is not ready for Learn.")
    return document


@router.get("/documents")
def list_learn_documents(user=Depends(get_current_user)):
    """List authorized redacted documents (max 200)."""
    try:
        result = (
            get_client()
            .table("documents")
            .select("id, original_name, file_type, uploaded_by, handover_id, status, created_at")
            .eq("status", "redacted")
        )
        if user.role != "admin":
            handovers = accessible_handover_ids(user) if getattr(user, "email_verified", False) else []
            if handovers:
                result = result.or_(f"uploaded_by.eq.{user.id},handover_id.in.({','.join(handovers)})")
            else:
                result = result.eq("uploaded_by", str(user.id))
        result = result.order("id").limit(200).execute()
        items = []
        for record in result.data or []:
            if access_reason(user, record) is None:
                continue
            indexed = is_document_indexed(str(record["id"]))
            items.append({
                "id": str(record["id"]),
                "filename": record["original_name"],
                "uploaded_at": record.get("created_at"),
                "type": str(record.get("file_type") or "").lstrip(".").upper() or "DOC",
                "indexing_status": "indexed" if indexed else "not_indexed",
            })
        return {"documents": items}
    except Exception as error:
        logger.warning("Unable to list Learn documents")
        raise HTTPException(503, "Unable to load documents.") from error


@router.post("/documents/{document_id}/index")
async def retry_index(document_id: UUID, user=Depends(get_current_user)):
    """Authorization is rechecked by the shared secure Supabase indexing bridge."""
    return await run_in_threadpool(index_document_from_supabase, str(document_id), user)


@router.post("/ask")
async def ask_document(request: AskRequest, user=Depends(get_current_user)):
    """Authorize first, then retrieve ONLY this document's redacted chunks."""
    document = await run_in_threadpool(_authorized_document, request.document_id, user)

    try:
        safe_question = await run_in_threadpool(_safe_chat_text, request.question)
        chunks = await run_in_threadpool(
            search_redacted_document,
            safe_question,
            str(request.document_id),
            request.top_k,
        )
    except Exception as error:
        logger.warning("Learn retrieval failed")
        raise HTTPException(503, "Document search is temporarily unavailable.") from error
    if not chunks:
        raise HTTPException(409, "Document has not been indexed. Retry indexing first.")

    try:
        handover = await run_in_threadpool(_handover, document, user)
        response, chunks = await run_in_threadpool(_grounded_answer, handover, safe_question, safe_question, chunks)
        answer = response.answer
    except Exception as error:
        logger.warning("Learn model request failed")
        raise HTTPException(503, "AI model unavailable. Check that Ollama is running.") from error

    if handover:
        current = await run_in_threadpool(_authorized_document, request.document_id, user)
        permitted = await run_in_threadpool(_handover, current, user)
        if not permitted or permitted["id"] != handover["id"]:
            raise HTTPException(404, "Handover no longer available.")

    return {
        "answer": answer,
        "sources": [
            {"filename": chunk.get("filename", "Document"), "location": chunk["location"]}
            for chunk in chunks if response.status == "answered"
        ],
    }
