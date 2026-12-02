// Frontend fixtures only. ExampleCorp is a fictional company; these gaps never
// identify real people, emails or Supabase records. Data lives in memory and
// resets when the page reloads.

export const DEMO_HANDOVER_ID = "demo";

const DAY = 24 * 60 * 60 * 1000;
const LATENCY_MS = 250;
const STATUSES = ["open", "answered", "dismissed"];

function daysAgo(days) {
  return new Date(Date.now() - days * DAY).toISOString();
}

const SAMPLE_GAPS = [
  {
    question: "Who approves ExampleCorp invoice exceptions above the monthly limit?",
    times_asked: 4, status: "open", created: 12, lastAsked: 1,
  },
  {
    question: "Where is the backup schedule for the ExampleCorp reporting database documented?",
    times_asked: 3, status: "open", created: 9, lastAsked: 2,
  },
  {
    question: "Which vendor team handles renewals for the analytics licence, and how much notice do they need?",
    times_asked: 1, status: "open", created: 3, lastAsked: 3,
  },
  {
    question: "How do I request access to the ExampleCorp staging environment?",
    times_asked: 5, status: "answered", created: 20, lastAsked: 4, answered: 6,
    answer: "Submit a request in the internal service desk under \"Environment access\". The team lead role approves it, usually within one business day.",
  },
  {
    question: "Which shared folder holds the signed client contracts?",
    times_asked: 3, status: "answered", created: 18, lastAsked: 5, answered: 10,
    answer: "Contracts → Signed → current year, in the ExampleCorp shared drive. Only the contracts group can open it; ask the team lead role to add you.",
  },
  {
    question: "What happens to the weekly status report while the team lead is away?",
    times_asked: 2, status: "answered", created: 15, lastAsked: 7, answered: 8,
    answer: "The deputy role sends it on Friday using the same template. Skip the budget section; finance adds it the following Monday.",
  },
  {
    question: "When does the quarterly security review take place?",
    times_asked: 2, status: "answered", created: 14, lastAsked: 11, answered: 12,
    answer: "In the second week of each quarter. The calendar invite comes from the security team; bring the access list export.",
  },
  {
    question: "Can I still use the old ticketing tool?",
    times_asked: 1, status: "dismissed", created: 16, lastAsked: 16,
  },
];

// handoverId -> array of gaps
const stores = new Map();
let nextId = 1;

function seed(handoverId) {
  return SAMPLE_GAPS.map((sample) => ({
    id: `${handoverId}:gap-${nextId++}`,
    question: sample.question,
    times_asked: sample.times_asked,
    status: sample.status,
    answer: sample.answer ?? null,
    answered_at: sample.answered === undefined ? null : daysAgo(sample.answered),
    created_at: daysAgo(sample.created),
    last_asked_at: daysAgo(sample.lastAsked),
  }));
}

function storeFor(handoverId) {
  const key = String(handoverId || DEMO_HANDOVER_ID);
  if (!stores.has(key)) stores.set(key, seed(key));
  return stores.get(key);
}

function findGap(gapId) {
  for (const gaps of stores.values()) {
    const gap = gaps.find((item) => item.id === gapId);
    if (gap) return gap;
  }
  return null;
}

/** Compares questions ignoring case and extra spaces. */
export function normalizeQuestion(question) {
  return String(question ?? "").trim().replace(/\s+/g, " ").toLowerCase();
}

// Resolves with copies after a short delay, like a network call.
function respond(produce) {
  return new Promise((resolve, reject) => {
    setTimeout(() => {
      try {
        resolve(structuredClone(produce()));
      } catch (error) {
        reject(error);
      }
    }, LATENCY_MS);
  });
}

export function mockListGaps(handoverId) {
  return respond(() => storeFor(handoverId));
}

export function mockAddGap(handoverId, question) {
  return respond(() => {
    const text = String(question ?? "").trim().replace(/\s+/g, " ");
    if (!text) throw new Error("Enter a question.");
    if (text.length > 500) throw new Error("Keep the question under 500 characters.");

    const gaps = storeFor(handoverId);
    const now = new Date().toISOString();
    const existing = gaps.find((gap) => normalizeQuestion(gap.question) === normalizeQuestion(text));
    if (existing) {
      existing.times_asked += 1;
      existing.last_asked_at = now;
      return { gap: existing, merged: true };
    }

    const gap = {
      id: `${handoverId || DEMO_HANDOVER_ID}:gap-${nextId++}`,
      question: text,
      times_asked: 1,
      status: "open",
      answer: null,
      answered_at: null,
      created_at: now,
      last_asked_at: now,
    };
    gaps.push(gap);
    return { gap, merged: false };
  });
}

export function mockAnswerGap(gapId, answer) {
  return respond(() => {
    const text = String(answer ?? "").trim();
    if (!text) throw new Error("Write an answer before saving.");
    if (text.length > 5000) throw new Error("Keep the answer under 5000 characters.");
    const gap = findGap(gapId);
    if (!gap) throw new Error("This gap no longer exists.");
    gap.answer = text;
    gap.status = "answered";
    gap.answered_at = new Date().toISOString();
    return gap;
  });
}

export function mockUpdateGapStatus(gapId, status) {
  return respond(() => {
    if (!STATUSES.includes(status)) throw new Error("Unknown status.");
    const gap = findGap(gapId);
    if (!gap) throw new Error("This gap no longer exists.");
    if (status === "answered" && !gap.answer) throw new Error("Write an answer first.");
    gap.status = status;
    return gap;
  });
}
