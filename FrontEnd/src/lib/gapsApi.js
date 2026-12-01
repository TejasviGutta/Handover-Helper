// Data layer for the "Close the gaps" page.
//
// These functions currently use in-memory sample data (mockGaps.js). To connect
// the backend, replace each body with a handoverApi(...) call and keep the same
// signatures and return shapes so the page does not change.
//
// Gap shape:
//   { id, question, times_asked, status: "open" | "answered" | "dismissed",
//     answer, answered_at, created_at, last_asked_at }

import {
  mockAddGap,
  mockAnswerGap,
  mockListGaps,
  mockUpdateGapStatus,
} from "./mockGaps.js";

// Later: handoverApi(`/handovers/${handoverId}/gaps`)
/** @returns {Promise<Gap[]>} */
export function listGaps(handoverId) {
  return mockListGaps(handoverId);
}

// Later: handoverApi(`/handovers/${handoverId}/gaps`, { method: "POST", body: { question } })
// The backend should merge duplicates (case and extra spaces ignored) by
// increasing times_asked instead of adding a new gap.
/** @returns {Promise<{ gap: Gap, merged: boolean }>} */
export function addGap(handoverId, question) {
  return mockAddGap(handoverId, question);
}

// Later: handoverApi(`/gaps/${gapId}/answer`, { method: "PUT", body: { answer } })
/** Saves the answer and marks the gap answered. @returns {Promise<Gap>} */
export function answerGap(gapId, answer) {
  return mockAnswerGap(gapId, answer);
}

// Later: handoverApi(`/gaps/${gapId}`, { method: "PATCH", body: { status } })
/** @returns {Promise<Gap>} */
export function updateGapStatus(gapId, status) {
  return mockUpdateGapStatus(gapId, status);
}

/**
 * @typedef {Object} Gap
 * @property {string} id
 * @property {string} question
 * @property {number} times_asked
 * @property {"open" | "answered" | "dismissed"} status
 * @property {string | null} answer
 * @property {string | null} answered_at
 * @property {string} created_at
 * @property {string} last_asked_at
 */
