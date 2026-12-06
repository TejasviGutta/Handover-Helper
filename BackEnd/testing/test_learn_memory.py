"""Memory route tests use mocks; no Supabase or model calls."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from app.auth import get_current_user
from app.main import app
from app.ai.learn_answer import LearnAnswer

USER = SimpleNamespace(id=str(uuid4()), email='owner@example.test', role='employee')
DOC, CONV, REQ = (str(uuid4()) for _ in range(3))
CHUNKS = [{'text': 'redacted document', 'location': 'Chunk 1'}]
PAIR = [{'id': 1, 'role': 'user', 'content': 'Question', 'sources': []},
        {'id': 2, 'role': 'assistant', 'content': 'Answer', 'sources': [{'filename': 'Document', 'location': 'Chunk 1'}]}]


def setup_function():
    app.dependency_overrides[get_current_user] = lambda: USER


def teardown_function():
    app.dependency_overrides.clear()


def post(client, request_id=REQ, document=DOC):
    return client.post(f'/learn/conversations/{CONV}/ask', json={
        'document_id': document, 'question': 'Question', 'request_id': request_id})


def test_create_and_list_conversations_scoped_to_user_and_document():
    db = MagicMock()
    db.table.return_value.insert.return_value.execute.return_value.data = [{'id': CONV}]
    db.table.return_value.select.return_value.eq.return_value.eq.return_value.order.return_value.execute.return_value.data = [{'id': CONV}, {'id': str(uuid4())}]
    with TestClient(app) as c, patch('app.routers.learn._authorized_document'), patch('app.routers.learn.get_client', return_value=db):
        assert c.post('/learn/conversations', json={'document_id': DOC}).json()['conversation']['id'] == CONV
        assert len(c.get('/learn/conversations', params={'document_id': DOC}).json()['conversations']) == 2
    assert db.table.return_value.insert.call_args.args[0]['owner_id'] == USER.id


def test_followup_saves_only_redacted_pair_and_restores_messages():
    db = MagicMock()
    db.rpc.return_value.execute.return_value.data = [{**PAIR[0], 'content': 'safe question'}, PAIR[1]]
    history = [{'role': 'user', 'content': 'Previous question'}, {'role': 'assistant', 'content': 'Previous answer'}]
    with TestClient(app) as c, patch('app.routers.learn._conversation', return_value={}), patch('app.routers.learn._messages', side_effect=[[], history, PAIR]), patch('app.routers.learn._safe_chat_text', side_effect=['safe question', 'safe answer']), patch('app.routers.learn.search_redacted_document', return_value=CHUNKS) as search, patch('app.routers.learn.answer_with_context', return_value=LearnAnswer('answered', 'raw answer')) as model, patch('app.routers.learn.get_client', return_value=db):
        assert post(c).status_code == 200
        assert c.get(f'/learn/conversations/{CONV}/messages', params={'document_id': DOC}).json()['messages'] == PAIR
    assert model.call_args.args == ('safe question', CHUNKS, history)
    assert search.call_args.args[0] == 'safe question\nPrevious question'
    assert db.rpc.call_args.args[1]['p_question'] == 'safe question'
    assert db.rpc.call_args.args[1]['p_answer'] == 'safe answer'


def test_retry_returns_saved_pair_without_model():
    with TestClient(app) as c, patch('app.routers.learn._conversation', return_value={}), patch('app.routers.learn._messages', return_value=PAIR), patch('app.routers.learn._safe_chat_text', return_value='Question'), patch('app.routers.learn.answer_with_context') as model:
        assert post(c).json()['messages'] == PAIR
        model.assert_not_called()


def test_reused_request_id_cannot_return_answer_to_different_question():
    with (
        TestClient(app) as client,
        patch('app.routers.learn._conversation', return_value={}),
        patch('app.routers.learn._messages', return_value=PAIR),
        patch('app.routers.learn._safe_chat_text', return_value='Different question'),
        patch('app.routers.learn.answer_with_context') as model,
    ):
        assert post(client).status_code == 409
        model.assert_not_called()


def test_denies_other_owner_or_document_and_revoked_access():
    from fastapi import HTTPException
    for error in (HTTPException(404, 'Conversation not found.'), HTTPException(404, 'Document not found.')):
        with TestClient(app) as c, patch('app.routers.learn._conversation', side_effect=error), patch('app.routers.learn.search_redacted_document') as search:
            assert post(c).status_code == 404
            search.assert_not_called()


def test_conversation_query_checks_owner_and_document():
    from fastapi import HTTPException
    from app.routers.learn import _conversation
    import pytest
    db = MagicMock()
    db.table.return_value.select.return_value.eq.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
    with patch('app.routers.learn._authorized_document'), patch('app.routers.learn.get_client', return_value=db):
        with pytest.raises(HTTPException) as error:
            _conversation(CONV, DOC, USER)
    assert error.value.status_code == 404
    query = db.table.return_value.select.return_value.eq.return_value
    query.eq.assert_called_once_with('owner_id', USER.id)
    query.eq.return_value.eq.assert_called_once_with('document_id', DOC)


def test_model_and_save_failures_do_not_return_success():
    db = MagicMock()
    db.rpc.return_value.execute.side_effect = RuntimeError('database failure')
    with TestClient(app) as c, patch('app.routers.learn._conversation', return_value={}), patch('app.routers.learn._messages', return_value=[]), patch('app.routers.learn._safe_chat_text', side_effect=lambda text: text), patch('app.routers.learn.search_redacted_document', return_value=CHUNKS), patch('app.routers.learn.answer_with_context', side_effect=RuntimeError('model')):
        assert post(c).status_code == 503
    with TestClient(app) as c, patch('app.routers.learn._conversation', return_value={}), patch('app.routers.learn._messages', return_value=[]), patch('app.routers.learn._safe_chat_text', side_effect=lambda text: text), patch('app.routers.learn.search_redacted_document', return_value=CHUNKS), patch('app.routers.learn.answer_with_context', return_value=LearnAnswer('answered', 'answer')), patch('app.routers.learn.get_client', return_value=db):
        assert post(c).status_code == 502


def test_redaction_failure_never_calls_model():
    with TestClient(app) as c, patch('app.routers.learn._conversation', return_value={}), patch('app.routers.learn._messages', return_value=[]), patch('app.routers.learn.redact_text', side_effect=RuntimeError('redactor')), patch('app.routers.learn.answer_with_context') as model:
        assert post(c).status_code == 503
        model.assert_not_called()


def test_redaction_collapses_per_message_labels_and_common_secrets():
    from app.routers.learn import _safe_chat_text
    with patch('app.routers.learn.redact_text', side_effect=lambda text: (text.replace('Alice', '[PERSON_1]'), {})):
        assert _safe_chat_text('Alice password=hunter2') == '[REDACTED] password=[SECRET]'


def test_credential_filter_still_works_when_presidio_misses_input():
    from app.routers.learn import _safe_chat_text
    with patch('app.routers.learn.redact_text', side_effect=lambda text: (text, {})):
        question = 'password is "fake two words"\naccess_token: fake-token\nHow do I rotate credentials?'
        result = _safe_chat_text(question)
    assert 'fake' not in result
    assert 'How do I rotate credentials?' in result


def test_invalid_payload_does_not_echo_question():
    with TestClient(app) as client:
        response = post(client, request_id='not-a-uuid')
    assert response.status_code == 422
    assert response.json() == {'detail': 'Invalid Learn request.'}


def test_missing_memory_table_is_reported_without_disabling_stateless_api():
    from postgrest.exceptions import APIError

    with (
        TestClient(app) as client,
        patch('app.routers.learn._authorized_document'),
        patch('app.routers.learn.get_client', side_effect=APIError({
            'code': 'PGRST205', 'message': 'Table missing',
        })),
    ):
        response = client.get('/learn/conversations', params={'document_id': DOC})

    assert response.status_code == 200
    assert response.json() == {'conversations': [], 'memory_available': False}

def test_human_evidence_scopes_answers_to_authorized_handover():
    from app.routers.learn import _grounded_answer
    from tests.fake_gaps_db import FakeGapsDB, gap_row

    own, other = str(uuid4()), str(uuid4())
    question = "What is the procedure?"
    db = FakeGapsDB([
        gap_row(other, question, status="answered", answer="Other handover"),
        gap_row(own, question, status="dismissed", answer="Dismissed answer"),
        gap_row(own, question, status="open"),
        gap_row(own, question, status="answered", answer="Sensitive answer"),
    ])
    with (patch("app.routers.learn.get_client", return_value=db),
          patch("app.routers.learn._safe_chat_text", return_value="[REDACTED]") as redact,
          patch("app.routers.learn.answer_with_context") as model):
        answer, sources = _grounded_answer({"id": own}, question, question, CHUNKS)
    assert answer == LearnAnswer("answered", "[REDACTED]")
    assert sources[0]["filename"] == "Answered knowledge gap"
    assert [call.args[0] for call in redact.call_args_list] == ["Sensitive answer", question]
    model.assert_not_called()


def test_technical_failure_and_denied_request_never_record_gap():
    from fastapi import HTTPException
    with (TestClient(app) as client, patch("app.routers.learn.get_client") as db,
          patch("app.routers.learn._conversation", return_value={}) as access,
          patch("app.routers.learn._messages", return_value=[]),
          patch("app.routers.learn._safe_chat_text", side_effect=lambda text: text),
          patch("app.routers.learn.search_redacted_document", return_value=CHUNKS),
          patch("app.routers.learn.answer_with_context", side_effect=TimeoutError)):
        assert post(client).status_code == 503
        access.side_effect = HTTPException(404)
        assert post(client).status_code == 404
        db.assert_not_called()


@pytest.mark.parametrize(("status", "member_role", "expected_rpc"), [
    ("insufficient_information", "contributor", "save_learn_exchange_with_gap"),
    ("insufficient_information", "viewer", "save_learn_exchange"),
    ("out_of_scope", "contributor", "save_learn_exchange"),
    ("answered", "contributor", "save_learn_exchange"),
])
def test_gap_intent_uses_the_atomic_rpc_only_for_eligible_questions(status, member_role, expected_rpc):
    handover_id = str(uuid4())
    handover = {"id": handover_id, "member_role": member_role}
    saved = [dict(PAIR[0], content="Safe  question"), PAIR[1]]
    db = MagicMock()
    db.rpc.return_value.execute.return_value.data = saved
    with (TestClient(app) as client,
          patch("app.routers.learn._conversation", return_value={}),
          patch("app.routers.learn._messages", return_value=[]),
          patch("app.routers.learn._safe_chat_text", side_effect=["Safe  question", "Answer"]),
          patch("app.routers.learn.search_redacted_document", return_value=CHUNKS),
          patch("app.routers.learn._handover", return_value=handover),
          patch("app.routers.learn._grounded_answer", return_value=(LearnAnswer(status, "Answer"), CHUNKS)),
          patch("app.routers.learn.get_client", return_value=db)):
        assert post(client).status_code == 200
    name, payload = db.rpc.call_args.args
    assert name == expected_rpc
    assert payload["p_question"] == "Safe  question"
    if name == "save_learn_exchange_with_gap":
        assert payload["p_gap_handover"] == handover_id
        assert payload["p_gap_question"] == "Safe question"
        assert payload["p_normalized_question"] == "safe question"
    else:
        assert "p_gap_handover" not in payload
