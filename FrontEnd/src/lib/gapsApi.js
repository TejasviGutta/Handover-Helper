// Data layer for the "Close the gaps" page.
//
// Real handovers use the backend:
//   GET   /handovers/{handover_id}/gaps
//   POST  /handovers/{handover_id}/gaps
//   PUT   /gaps/{gap_id}/answer
//   PATCH /gaps/{gap_id}/status
// The demo handover (DEMO_HANDOVER_ID) keeps using the in-memory sample data in
// mockGaps.js. The page only uses it when the backend is not reachable.
//
// Gap shape:
//   { id, handover_id, question, times_asked, status: "open" | "answered" | "dismissed",
//     answer, answered_at, created_at, last_asked_at }

import { supabase } from "./supabaseClient.js";
import {
  DEMO_HANDOVER_ID,
  mockAddGap,
  mockAnswerGap,
  mockListGaps,
  mockUpdateGapStatus,
} from "./mockGaps.js";

const apiRoot = (import.meta.env.VITE_API_URL || "/api").replace(/\/+$/, "");

// Thrown when the backend cannot be reached at all (network error, or the dev
// proxy answering because the backend process is not running).
export class GapsUnavailableError extends Error {
  constructor() {
    super("The server is not reachable right now. Check that the backend is running and try again.");
    this.name = "GapsUnavailableError";
  }
}

// Thrown when the backend answers with an error status.
export class GapsApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "GapsApiError";
    this.status = status;
  }
}

function readableDetail(detail, status) {
  if (typeof detail === "string") return detail;
  // FastAPI validation errors come back as a list of {loc, msg}.
  if (Array.isArray(detail) && detail.length) {
    return "Some fields are missing or too long. Check your text and try again.";
  }
  if (status === 401) return "Your session expired. Sign in again.";
  return `Request failed (${status}).`;
}

async function request(path, { method = "GET", body, signal } = {}) {
  const { data } = await supabase.auth.getSession();
  if (!data.session) throw new GapsApiError("Sign in to see your handovers.", 401);

  let response;
  try {
    response = await fetch(apiRoot + path, {
      method,
      headers: {
        Authorization: `Bearer ${data.session.access_token}`,
        ...(body && { "Content-Type": "application/json" }),
      },
      body: body && JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new GapsUnavailableError();
  }

  const result = await response.json().catch(() => null);
  if (!response.ok) {
    // A 5xx without a JSON detail did not come from the API itself.
    if (response.status >= 500 && typeof result?.detail !== "string") {
      throw new GapsUnavailableError();
    }
    throw new GapsApiError(readableDetail(result?.detail, response.status), response.status);
  }
  return result;
}

const isDemo = (handoverId) => !handoverId || handoverId === DEMO_HANDOVER_ID;
const enc = encodeURIComponent;

/** Handovers the user can see, with can_write / can_edit flags. */
export function listHandovers(options) {
  return request("/handovers", options);
}

/**
 * Gaps across every handover the user can access (admins: all handovers), for
 * the Admin "Knowledge Gaps" tab. No demo fallback: throws GapsUnavailableError
 * when the backend is not reachable.
 *
 * @param {"open" | "answered" | "dismissed" | "all"} [status="open"]
 * @param {{ limit?: number, signal?: AbortSignal }} [options] limit: 1-200, default 50
 * @returns {Promise<{ gaps: (Gap & { project_name: string })[],
 *   counts: { open: number, answered: number, dismissed: number } }>}
 *   gaps sorted by times_asked, then last_asked_at; counts cover every status.
 *   Link to a gap with closeGapsLink(gap).
 */
export function listAllGaps(status = "open", { limit, signal } = {}) {
  const params = new URLSearchParams({ status });
  if (limit !== undefined) params.set("limit", String(limit));
  return request(`/gaps?${params}`, { signal });
}

/** Close the gaps page URL that opens this gap directly. */
export function closeGapsLink(gap) {
  const params = new URLSearchParams({ handover: gap.handover_id, gap: gap.id });
  return `/close-gaps?${params}`;
}

/** @returns {Promise<Gap[]>} sorted by times_asked, then last_asked_at */
export async function listGaps(handoverId) {
  if (isDemo(handoverId)) return mockListGaps(handoverId);
  const result = await request(`/handovers/${enc(handoverId)}/gaps`);
  return result.gaps;
}

/**
 * Adds a question, or counts it again if the same question (ignoring case and
 * extra spaces) already exists.
 * @returns {Promise<{ gap: Gap, merged: boolean }>}
 */
export async function addGap(handoverId, question) {
  if (isDemo(handoverId)) return mockAddGap(handoverId, question);
  const result = await request(`/handovers/${enc(handoverId)}/gaps`, {
    method: "POST",
    body: { question },
  });
  return { gap: result.gap, merged: !result.created };
}

/** Saves the answer and marks the gap answered. @returns {Promise<Gap>} */
export function answerGap(gapId, answer) {
  if (String(gapId).startsWith(`${DEMO_HANDOVER_ID}:`)) return mockAnswerGap(gapId, answer);
  return request(`/gaps/${enc(gapId)}/answer`, { method: "PUT", body: { answer } });
}

/** Dismisses ("dismissed") or reopens ("open") a gap. @returns {Promise<Gap>} */
export function updateGapStatus(gapId, status) {
  if (String(gapId).startsWith(`${DEMO_HANDOVER_ID}:`)) return mockUpdateGapStatus(gapId, status);
  return request(`/gaps/${enc(gapId)}/status`, { method: "PATCH", body: { status } });
}

/**
 * @typedef {Object} Gap
 * @property {string} id
 * @property {string} handover_id
 * @property {string} question
 * @property {number} times_asked
 * @property {"open" | "answered" | "dismissed"} status
 * @property {string | null} answer
 * @property {string | null} answered_at
 * @property {string} created_at
 * @property {string} last_asked_at
 */
