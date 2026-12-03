import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { supabase } from "../lib/supabaseClient.js";
import useLearnSession from "../components/learn/useLearnSession.js";
import { SUGGESTIONS } from "../components/learn/mockLearn.js";
import { fetchLearnDocuments, askLearnQuestion, retryLearnIndex, fetchConversations, createConversation, fetchConversationMessages } from "../components/learn/learnApi.js";
import Sources from "../components/learn/Sources.jsx";
import { useRole } from "../lib/useRole.js";
import { canAccessAdmin } from "../lib/roles.js";
import { HandoverHeading, HandoverNavbar, StepTracker, workflowCard, workflowMain, workflowPrimary, workflowSecondary } from "../components/HandoverPageChrome.jsx";
import "./Learn.css";

function savedId(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(key);
    localStorage.setItem(key, value);
  } catch {
    // The workspace still works when browser storage is unavailable.
  }
  return null;
}

function InlineText({ text }) {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**")) return <strong key={index}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`") && part.endsWith("`")) return <code key={index}>{part.slice(1, -1)}</code>;
    return part;
  });
}

function FileIcon({ type = "DOC" }) {
  return <span className={`learn-file-icon learn-file-${type.toLowerCase()}`} aria-hidden="true">{type}</span>;
}

function AnswerText({ text }) {
  return text.split("\n\n").map((block, index) => {
    const lines = block.split("\n");
    if (lines.every((line) => /^[-*] /.test(line))) {
      return <ul key={index}>{lines.map((line, item) => <li key={item}>{<InlineText text={line.slice(2)} />}</li>)}</ul>;
    }
    if (lines.every((line) => /^\d+\. /.test(line))) {
      return <ol key={index}>{lines.map((line, item) => <li key={item}>{<InlineText text={line.replace(/^\d+\. /, "")} />}</li>)}</ol>;
    }
    if (/^#{1,3} /.test(block) && lines.length === 1) return <h3 key={index}>{block.replace(/^#{1,3} /, "")}</h3>;
    return <p key={index}><InlineText text={block} /></p>;
  });
}

function SendIcon() {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="m4 4 17 8-17 8 3-8-3-8Z" /><path d="M7 12h14" /></svg>;
}

// Exported separately so empty-document and communication failures can be tested without auth or real data.
export function LearnWorkspace({ user, documents = [], respond = askLearnQuestion, loadingDocuments = false, loadingError = "", reloadDocuments, retryIndex, retryingId }) {
  const navigate = useNavigate();
  const { role, isDeparting } = useRole();
  const { state: arrival } = useLocation();
  const [query, setQuery] = useState("");
  const documentKey = `learn:document:${user.id}`;
  const [selectedId, setSelectedId] = useState(() => savedId(documentKey));
  const arrivalHandled = useRef(false);
  const conversationKey = `learn:conversation:${user.id}:${selectedId}`;
  const [conversations, setConversations] = useState([]);
  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [creating, setCreating] = useState(false);
  const [historyRevision, setHistoryRevision] = useState(0);
  const [memoryAvailable, setMemoryAvailable] = useState(true);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [signingOut, setSigningOut] = useState(false);
  const [authError, setAuthError] = useState("");
  const [documentsOpen, setDocumentsOpen] = useState(false);
  const request = useRef(null);
  const messageLog = useRef(null);
  const composer = useRef(null);
  const document = documents.find((item) => item.id === selectedId);
  const ready = document?.indexing_status === "indexed";
  const canAsk = ready && (conversationId || !memoryAvailable) && !loadingHistory && !creating;
  const retryKey = conversationId && selectedId
    ? `learn-pending:${user.id}:${selectedId}:${conversationId}` : null;
  const [interrupted, setInterrupted] = useState(false);
  const filtered = documents.filter((item) => item.filename.toLowerCase().includes(query.toLowerCase()));

  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (loadingDocuments || loadingError || !documents.length) return;
    const arrived = !arrivalHandled.current && documents.find((item) => item.id === arrival?.documentId);
    arrivalHandled.current = true;
    setSelectedId((current) => {
      if (arrived) return arrived.id;
      if (documents.some((item) => item.id === current)) return current;
      return documents[0]?.id ?? null;
    });
  }, [documents, arrival?.documentId, loadingDocuments, loadingError]);
  useEffect(() => { if (document) savedId(documentKey, document.id); }, [document, documentKey]);
  useEffect(() => {
    const log = messageLog.current;
    if (log && (messages.length || pending)) log.scrollTop = log.scrollHeight;
  }, [messages.length, pending, selectedId]);

  useEffect(() => {
    setConversations([]); setConversationId(null); setMessages([]); setMemoryAvailable(true);
    if (!document) {
      setLoadingHistory(false);
      return;
    }
    const controller = new AbortController();
    setLoadingHistory(true); setError("");
    fetchConversations(selectedId, { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) {
        const items = result.conversations ?? [];
        setMemoryAvailable(result.memory_available !== false);
        const remembered = savedId(conversationKey);
        setConversations(items);
        setConversationId(items.find((item) => item.id === remembered)?.id ?? items[0]?.id ?? null);
      }
    }).catch((failure) => { if (!controller.signal.aborted) setError(failure.message); })
      .finally(() => { if (!controller.signal.aborted) setLoadingHistory(false); });
    return () => controller.abort();
  }, [selectedId, historyRevision, conversationKey, Boolean(document)]);

  useEffect(() => {
    setMessages([]);
    setInterrupted(false);
    if (!selectedId || !conversationId || !conversations.some((item) => item.id === conversationId)) return;
    savedId(conversationKey, conversationId);
    const controller = new AbortController();
    setLoadingHistory(true); setError("");
    fetchConversationMessages(selectedId, conversationId, { signal: controller.signal }).then((items) => {
      if (controller.signal.aborted) return;
      setMessages(items.map((item) => ({ ...item, text: item.content })));
      const pendingId = sessionStorage.getItem(retryKey);
      if (pendingId && items.some((item) => item.request_id === pendingId && item.role === "assistant")) {
        sessionStorage.removeItem(retryKey);
      } else {
        setInterrupted(Boolean(pendingId));
      }
    }).catch((failure) => { if (!controller.signal.aborted) setError(failure.message); })
      .finally(() => { if (!controller.signal.aborted) setLoadingHistory(false); });
    return () => controller.abort();
  }, [selectedId, conversationId, retryKey]);

  async function newConversation() {
    if (!selectedId || creating || pending) return;
    setCreating(true); setError("");
    try {
      const item = await createConversation(selectedId);
      setConversations((current) => [item, ...current]);
      setConversationId(item.id); setMessages([]); setDraft("");
    } catch (failure) { setError(failure.message); }
    finally { setCreating(false); }
  }

  function selectDocument(id) {
    if (creating || id === selectedId) return;
    request.current?.abort();
    request.current = null;
    setConversationId(null);
    setConversations([]);
    setMessages([]);
    setSelectedId(id);
    setDraft("");
    setPending(false);
    setError("");
    setDocumentsOpen(false);
  }

  async function submit(event) {
    event?.preventDefault();
    const question = draft.trim();
    if (!canAsk || !question || question.length > 2000 || request.current) return;
    const documentId = document.id;
    const controller = new AbortController();
    request.current = controller;
    let requestId;
    try {
      if (conversationId) {
        requestId = sessionStorage.getItem(retryKey) ?? crypto.randomUUID();
        sessionStorage.setItem(retryKey, requestId);
      }
    } catch {
      request.current = null;
      setError("Unable to keep a retry ID in this browser. No question was sent.");
      return;
    }
    setError("");
    setPending(true);
    try {
      const result = await respond(question, documentId, { signal: controller.signal, conversationId, requestId });
      if (controller.signal.aborted || request.current !== controller) return;
      if (conversationId) sessionStorage.removeItem(retryKey);
      if (result.title) setConversations((items) => items.map((item) => item.id === conversationId ? { ...item, title: result.title } : item));
      setInterrupted(false);
      const received = conversationId ? result.messages.map((item) => ({ ...item, text: item.content })) : [
        { id: crypto.randomUUID(), role: "user", text: question },
        { id: crypto.randomUUID(), role: "assistant", text: result.answer, sources: result.sources },
      ];
      setMessages((current) => [...current, ...received.filter((item) => !current.some((saved) => saved.id === item.id))]);
      setDraft("");
    } catch (failure) {
      if (!controller.signal.aborted && request.current === controller) {
        setError(failure instanceof Error ? failure.message : "Question failed. Please try again.");
        setDraft(question);
        const uncertain = Boolean(conversationId && (!failure.status || failure.status === 502));
        if (conversationId && !uncertain) sessionStorage.removeItem(retryKey);
        setInterrupted(uncertain);
      }
    } finally {
      if (request.current === controller) { request.current = null; setPending(false); }
    }
  }

  async function signOut() {
    setSigningOut(true);
    setAuthError("");
    try {
      const { error: failure } = await supabase.auth.signOut();
      if (failure) throw failure;
      navigate("/");
    } catch { setAuthError("Could not sign out. Please try again."); }
    finally { setSigningOut(false); }
  }

  return (
    <div className="dash-shell admin-shell learn-page">
      <HandoverNavbar showAdmin={canAccessAdmin(role, isDeparting)} email={user.email} onSignOut={signOut} signingOut={signingOut} />
      {authError && <p className="learn-error rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700" role="alert">{authError}</p>}
      <main className={`learn-main ${workflowMain}`}>
        <HandoverHeading title="Learn">Understand your handover documents with AI.</HandoverHeading>
        {typeof arrival?.documentId === "string" && typeof arrival?.filename === "string" && (
          <p className="learn-arrival-notice" role="status">You arrived from Gather with {arrival.filename}. Your uploaded document will appear below if you have access. Select it to ask questions when indexing is ready.</p>
        )}
        <div className="mt-6"><StepTracker currentStep={2} /></div>
        <div className="learn-layout mt-6">
          <aside className={`learn-sidebar ${workflowCard}${documentsOpen ? " learn-sidebar-open" : ""}`} aria-label="Document selection">
            <button className="learn-mobile-documents" aria-expanded={documentsOpen} aria-controls="learn-document-panel" onClick={() => setDocumentsOpen(!documentsOpen)}>Your Documents ({documents.length}) <span>{documentsOpen ? "Hide" : "Choose"}</span></button>
            <div className="learn-document-panel" id="learn-document-panel">
              <div className="learn-sidebar-heading"><h2>Your Documents</h2><span>{filtered.length}</span></div>
              <p className="learn-sample-note">Documents you can access</p>
              <label className="learn-sr-only" htmlFor="learn-search">Search documents</label>
              <input className="workflow-field mt-3 mb-4 w-full" id="learn-search" type="search" placeholder="Search documents..." value={query} onChange={(event) => setQuery(event.target.value)} />
              {loadingDocuments && <p className="learn-sample-note" role="status">Loading your documents...</p>}
              {loadingError && <div className="learn-error" role="alert">{loadingError} <button className={workflowSecondary} type="button" onClick={reloadDocuments}>Retry loading</button></div>}
              <div className="learn-document-list">
                {!documents.length && (loadingDocuments || loadingError) ? null : !documents.length ? <div className="learn-empty-documents"><h3>No documents available.</h3><p>Upload documents to start learning about your handover.</p></div> : !filtered.length ? <p className="learn-no-results">No matching documents. Try another filename.</p> : filtered.map((item) => (
                  <button className={`learn-document${selectedId === item.id ? " is-selected" : ""}`} key={item.id} aria-pressed={selectedId === item.id} onClick={() => selectDocument(item.id)}>
                    <FileIcon type={item.type} /><span><strong>{item.filename}</strong><small>{item.indexing_status === "indexed" ? `${item.type} · Ready` : `${item.type} · Not indexed`}</small>{item.uploaded_at && <small>{new Date(item.uploaded_at).toLocaleString()}</small>}</span>
                  </button>
                ))}
              </div>
              <Link className={`learn-upload-link ${workflowSecondary}`} to="/upload">Go to Upload <span aria-hidden="true">&#8594;</span></Link>
            </div>
          </aside>
          <section className={`learn-chat ${workflowCard}`} aria-label="Handover Assistant">
            <header className="learn-chat-header">
              <h2>Handover Assistant</h2>
              {!memoryAvailable && <p role="status">Chat history is unavailable. You can still ask questions, but this chat will not be saved.</p>}
              {memoryAvailable && <div className="learn-conversation-controls">
                <label htmlFor="learn-conversation">Conversation</label>{" "}
                <select className="workflow-field" id="learn-conversation" value={conversationId ?? ""} disabled={!selectedId || loadingHistory || pending || creating} onChange={(event) => { setConversationId(event.target.value || null); setDraft(""); }}>
                  {!conversationId && <option value="">No conversation selected</option>}
                  {conversations.map((item) => <option key={item.id} value={item.id}>{item.title} · {new Date(item.created_at).toLocaleString()}</option>)}
                </select>{" "}
                <button className={workflowSecondary} type="button" onClick={newConversation} disabled={!selectedId || pending || creating || loadingHistory}>{creating ? "Creating..." : "New conversation"}</button>
                {loadingHistory && <span role="status"> Loading conversation...</span>}
                {error && <button className={workflowSecondary} type="button" onClick={() => setHistoryRevision((value) => value + 1)}>Reload conversations</button>}
              </div>}
              <p>{document ? <><FileIcon type={document.type} /><span>Currently learning from: <strong>{document.filename}</strong></span></> : "Select a document to begin."}</p>
              {document && !ready && <div className="learn-index-warning">
                <span>This document is saved but not indexed for AI yet.</span>
                <button className={workflowSecondary} type="button" onClick={() => retryIndex(document.id)} disabled={retryingId === document.id}>
                  {retryingId === document.id ? "Indexing..." : "Retry indexing"}
                </button>
              </div>}
            </header>
            <div ref={messageLog} className="learn-messages" role="log" aria-label="Conversation" aria-live="polite" aria-busy={pending}>
              {!messages.length && <div className="learn-welcome"><span className="learn-welcome-symbol" aria-hidden="true"><svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1Zm0 0v15" /></svg></span><h3>What would you like to learn?</h3><p>Select a document and ask questions to understand its content, responsibilities, and next steps.</p><div className="learn-suggestions">{SUGGESTIONS.map(([label, prompt]) => <button key={label} disabled={!ready || pending} onClick={() => { setDraft(prompt); composer.current?.focus(); }}>{label}<span aria-hidden="true">&#8594;</span></button>)}</div><small>Suggestions fill the input. Review your question, then send.</small></div>}
              {messages.map((message) => <article key={message.id} className={`learn-message learn-message-${message.role}`}><span className="learn-message-label">{message.role === "user" ? "You" : "Assistant"}</span><div className="learn-message-body"><AnswerText text={message.text} /></div>{message.role === "assistant" && <Sources sources={message.sources} />}</article>)}
              {pending && <div className="learn-pending" role="status"><span /> Searching redacted content and asking Qwen3...</div>}
            </div>
            <form className="learn-composer" onSubmit={submit}>
              {interrupted && <p role="status">The previous save was not confirmed. Re-enter the same question and retry, or reopen this conversation to check its saved history.</p>}
              {error && <p className="learn-error" role="alert">{error}</p>}
              <label className="learn-sr-only" htmlFor="learn-question">Question about the selected document</label>
              <div className="learn-composer-controls"><textarea className="workflow-field w-full" ref={composer} id="learn-question" rows="2" maxLength={2000} placeholder={conversationId || !memoryAvailable ? "Ask a question about this document..." : "Create a conversation to begin..."} value={draft} disabled={!canAsk || pending} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) { event.preventDefault(); submit(); }
              }} /><button className={workflowPrimary} type="submit" disabled={!canAsk || !draft.trim() || pending}><SendIcon />{interrupted ? "Retry" : "Send"}</button></div>
              <div className="learn-composer-note"><span>Answers use redacted document text. Verify important details.</span><span>{draft.length}/2000 | Shift + Enter for a new line</span></div>
            </form>
          </section>
        </div>
      </main>
    </div>
  );
}

export default function Learn() {
  const session = useLearnSession();
  const [documents, setDocuments] = useState([]);
  const [loadingDocuments, setLoadingDocuments] = useState(true);
  const [loadingError, setLoadingError] = useState("");
  const [revision, setRevision] = useState(0);
  const [retryingId, setRetryingId] = useState(null);

  useEffect(() => {
    if (!session.user) return;
    const controller = new AbortController();
    let active = true;
    setLoadingDocuments(true);
    setLoadingError("");
    fetchLearnDocuments({ signal: controller.signal }).then((items) => {
      if (active) setDocuments(items);
    }).catch((failure) => {
      if (active && !controller.signal.aborted) {
        setLoadingError(failure instanceof Error ? failure.message : "Unable to load documents.");
      }
    }).finally(() => {
      if (active) setLoadingDocuments(false);
    });
    return () => { active = false; controller.abort(); };
  }, [session.user?.id, revision]);

  async function retryIndex(documentId) {
    setRetryingId(documentId);
    setLoadingError("");
    try {
      await retryLearnIndex(documentId);
      setRevision((current) => current + 1);
    } catch (failure) {
      setLoadingError(failure instanceof Error ? failure.message : "Indexing failed.");
    } finally {
      setRetryingId(null);
    }
  }

  if (session.checking) return <div className="dash-shell admin-shell learn-page learn-session" role="status">Checking your session...</div>;
  if (session.error) return <div className="dash-shell admin-shell learn-page learn-session"><p role="alert">Unable to check your session.</p><Link to="/login">Go to Login</Link></div>;
  if (!session.user) return <Navigate to="/login" replace />;
  return (
    <LearnWorkspace
      key={session.user.id}
      user={session.user}
      documents={documents}
      respond={askLearnQuestion}
      loadingDocuments={loadingDocuments}
      loadingError={loadingError}
      reloadDocuments={() => setRevision((value) => value + 1)}
      retryIndex={retryIndex}
      retryingId={retryingId}
    />
  );
}
