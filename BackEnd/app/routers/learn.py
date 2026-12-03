"""Authenticated Learn API. Never return redacted_text or raw file bytes."""

import logging
import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from app.ai.learn_answer import answer_with_context
from app.ai.redacted_vector import is_document_indexed, search_redacted_document
from app.auth import get_current_user
from app.documents.indexing import index_document_from_supabase
from app.files.downloads import access_reason, get_document
from app.files.storage import get_client
from app.files.redact import redact_text
from app.permissions import accessible_handover_ids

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


def _conversation(conversation_id: UUID, document_id: UUID, user):
    _authorized_document(document_id, user)
    try:
        rows = (get_client().table('learn_conversations').select('id,owner_id,document_id,title,created_at,updated_at')
                .eq('id', str(conversation_id)).eq('owner_id', str(user.id))
                .eq('document_id', str(document_id)).limit(1).execute().data or [])
    except Exception as error:
        raise HTTPException(503, 'Unable to load conversation.') from error
    if not rows:
        raise HTTPException(404, 'Conversation not found.')
    return rows[0]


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
    await run_in_threadpool(_conversation, conversation_id, request.document_id, user)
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
        answer = await run_in_threadpool(answer_with_context, safe_question, chunks, history)
        safe_answer = await run_in_threadpool(_safe_chat_text, answer)
        if not safe_answer.strip() or len(safe_answer) > 20000: raise ValueError('Invalid answer')
    except Exception as error:
        logger.warning('Learn model or redaction unavailable (%s)', type(error).__name__)
        raise HTTPException(503, 'The answer could not be generated. No exchange was saved.') from error
    sources = [{'filename': 'Document', 'location': str(c['location'])} for c in chunks]
    # Recheck permission after the potentially long model call.
    await run_in_threadpool(_conversation, conversation_id, request.document_id, user)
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
    del document  # Never pass original metadata or file bytes into the LLM.
    try:
        chunks = await run_in_threadpool(
            search_redacted_document,
            request.question,
            str(request.document_id),
            request.top_k,
        )
    except Exception as error:
        logger.warning("Learn retrieval failed")
        raise HTTPException(503, "Document search is temporarily unavailable.") from error
    if not chunks:
        raise HTTPException(409, "Document has not been indexed. Retry indexing first.")

    try:
        answer = await run_in_threadpool(answer_with_context, request.question, chunks)
    except Exception as error:
        logger.warning("Learn model request failed")
        raise HTTPException(503, "AI model unavailable. Check that Ollama is running.") from error

    return {
        "answer": answer,
        "sources": [
            {"filename": "Document", "location": chunk["location"]}
            for chunk in chunks
        ],
    }
