import { supabase } from "../../lib/supabaseClient.js";

const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";

async function authorizedRequest(path, { method = "GET", body, signal } = {}) {
  const { data, error } = await supabase.auth.getSession();
  if (error || !data.session?.access_token) {
    const failure = new Error("Session expired. Please sign in again.");
    failure.status = 401;
    throw failure;
  }

  const response = await fetch(`${API_URL}${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${data.session.access_token}`,
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
    signal,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(typeof payload.detail === "string" ? payload.detail : "Server request failed.");
    error.status = response.status;
    throw error;
  }
  return payload;
}

export async function fetchLearnDocuments({ signal } = {}) {
  const data = await authorizedRequest("/learn/documents", { signal });
  return data.documents ?? [];
}

export function askLearnQuestion(question, documentId, { signal, conversationId, requestId } = {}) {
  const path = conversationId ? `/learn/conversations/${encodeURIComponent(conversationId)}/ask` : "/learn/ask";
  return authorizedRequest(path, {
    method: "POST",
    body: { document_id: documentId, question, top_k: 3, request_id: requestId },
    signal,
  });
}

export async function fetchConversations(documentId, { signal } = {}) {
  const result = await authorizedRequest(`/learn/conversations?document_id=${encodeURIComponent(documentId)}`, { signal });
  return result;
}

export async function createConversation(documentId) {
  const result = await authorizedRequest('/learn/conversations', { method: 'POST', body: { document_id: documentId } });
  return result.conversation;
}

export async function fetchConversationMessages(documentId, conversationId, { signal } = {}) {
  const result = await authorizedRequest(`/learn/conversations/${encodeURIComponent(conversationId)}/messages?document_id=${encodeURIComponent(documentId)}`, { signal });
  return result.messages ?? [];
}

export function retryLearnIndex(documentId) {
  return authorizedRequest(`/learn/documents/${encodeURIComponent(documentId)}/index`, {
    method: "POST",
  });
}
