import { useEffect, useRef, useState } from "react";
import { Link, NavLink, useNavigate, useSearchParams } from "react-router-dom";
import { supabase } from "../lib/supabaseClient.js";
import { useRole } from "../lib/useRole.js";
import { canAccessAdmin } from "../lib/roles.js";
import {
  GapsUnavailableError,
  addGap,
  answerGap,
  listGaps,
  listHandovers,
  updateGapStatus,
} from "../lib/gapsApi.js";
import { DEMO_HANDOVER_ID } from "../lib/mockGaps.js";
import "../styles/dashboard.css";
import "../styles/admin.css";
import "../styles/create-quiz.css";
import "../styles/landing.css";
import "./CloseGaps.css";

const FILTERS = [
  { key: "open", label: "Open" },
  { key: "answered", label: "Answered" },
  { key: "all", label: "All" },
];

const STATUS_LABELS = { open: "Open", answered: "Answered", dismissed: "Not needed" };

function moveNavbarGlow(event) {
  if (event.pointerType !== "mouse") return;
  const bounds = event.currentTarget.getBoundingClientRect();
  event.currentTarget.style.setProperty("--glow-x", `${event.clientX - bounds.left}px`);
  event.currentTarget.style.setProperty("--glow-y", `${event.clientY - bounds.top}px`);
}

const navClass = ({ isActive }) => (isActive ? "is-active" : undefined);

// A missing flag means the backend didn't say, so allow it.
function allowed(flag) {
  return flag === undefined || flag === null ? true : Boolean(flag);
}

function byPriority(a, b) {
  if (b.times_asked !== a.times_asked) return b.times_asked - a.times_asked;
  return new Date(b.last_asked_at) - new Date(a.last_asked_at);
}

function matchesFilter(gap, filter) {
  return filter === "all" || gap.status === filter;
}

function formatDate(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function DateText({ iso }) {
  return <time dateTime={iso}>{formatDate(iso)}</time>;
}

function StatusPill({ status }) {
  return <span className={`gaps-pill gaps-pill-${status}`}>{STATUS_LABELS[status] ?? status}</span>;
}

// Inline icons, same approach as the other pages (no icon library is installed).
function ChevronRightIcon() {
  return (
    <svg className="gaps-chevron" width="16" height="16" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true" focusable="false">
      <path d="m9 6 6 6-6 6" />
    </svg>
  );
}

function AskedIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"
      focusable="false">
      <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12Z" />
    </svg>
  );
}

function formatPercent(closed, total) {
  if (!total) return "0%";
  return `${Number(((closed / total) * 100).toFixed(1))}%`;
}

function askedText(count) {
  return `Asked ${count} ${count === 1 ? "time" : "times"}`;
}

export default function CloseGaps() {
  const navigate = useNavigate();
  const { role, isDeparting } = useRole();
  const showAdmin = canAccessAdmin(role, isDeparting);
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedId = searchParams.get("handover") ?? "";
  // Deep link: /close-gaps?handover=<id>&gap=<gap_id> opens that gap directly.
  const requestedGapId = searchParams.get("gap") ?? "";

  const [email, setEmail] = useState("");
  // "loading" | "ready" | "unreachable" (demo data) | "error" (e.g. signed out)
  const [handoverState, setHandoverState] = useState("loading");
  const [handovers, setHandovers] = useState([]);
  const [handoversError, setHandoversError] = useState("");

  const [loaded, setLoaded] = useState({ handoverId: null, gaps: [] });
  // The last failed load. It only applies to the handover and retry it came from,
  // so switching handovers or pressing "Try again" clears it without an effect.
  const [loadFailure, setLoadFailure] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [filter, setFilter] = useState("open");
  const [selectedId, setSelectedId] = useState(null);
  const [draft, setDraft] = useState("");
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(null);
  const [message, setMessage] = useState("");
  const [actionError, setActionError] = useState("");

  const [addOpen, setAddOpen] = useState(false);
  const [newQuestion, setNewQuestion] = useState("");
  const [addError, setAddError] = useState("");

  const tabRefs = useRef({});
  const detailHeading = useRef(null);
  const addButton = useRef(null);
  const addInput = useRef(null);
  const answerInput = useRef(null);

  // Demo data is only used when the backend can't be reached. Otherwise the
  // requested handover is shown, or the first one if it isn't in the list.
  const demo = handoverState === "unreachable";
  const requestedHandover = handovers.find((item) => item.id === requestedId) ?? null;
  const handover = requestedHandover ?? handovers[0] ?? null;
  const noHandovers = handoverState === "ready" && handovers.length === 0;
  const activeId = demo ? DEMO_HANDOVER_ID : handover?.id ?? null;
  // Lets async actions notice that the user switched handovers meanwhile.
  const activeRef = useRef(activeId);
  const waitingForHandovers = handoverState === "loading";
  const canAnswer = demo || (handover !== null && allowed(handover.can_edit));
  const canAdd = demo || (handover !== null && allowed(handover.can_write));

  const loadError =
    loadFailure && loadFailure.handoverId === activeId && loadFailure.reloadKey === reloadKey
      ? loadFailure.message
      : "";

  // Reset the answer editor when another gap or handover is selected. Adjusting
  // state during render avoids an extra render with the previous gap's draft.
  const editorKey = `${activeId}|${selectedId}`;
  const [editorFor, setEditorFor] = useState(editorKey);
  if (editorFor !== editorKey) {
    setEditorFor(editorKey);
    setEditing(false);
    setDraft("");
    setActionError("");
  }

  const gaps = loaded.handoverId === activeId ? loaded.gaps : [];
  const loading =
    activeId !== null && !waitingForHandovers && loaded.handoverId !== activeId && !loadError;
  const openCount = gaps.filter((gap) => gap.status === "open").length;
  const answeredCount = gaps.filter((gap) => gap.status === "answered").length;
  const dismissedCount = gaps.filter((gap) => gap.status === "dismissed").length;
  const closedCount = gaps.length - openCount;
  const visible = gaps.filter((gap) => matchesFilter(gap, filter)).sort(byPriority);
  const selected = gaps.find((gap) => gap.id === selectedId) ?? null;
  const counts = { open: openCount, answered: answeredCount, all: gaps.length };

  useEffect(() => {
    supabase.auth.getUser().then(({ data }) => setEmail(data.user?.email ?? ""));
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    listHandovers({ signal: controller.signal })
      .then((rows) => {
        if (controller.signal.aborted) return;
        setHandovers(Array.isArray(rows) ? rows : []);
        setHandoverState("ready");
      })
      .catch((error) => {
        if (controller.signal.aborted) return;
        setHandovers([]);
        if (error instanceof GapsUnavailableError) {
          // Backend not reachable: keep the page usable with sample data.
          setHandoverState("unreachable");
        } else {
          setHandoversError(error.message || "Your handovers could not be loaded.");
          setHandoverState("error");
        }
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    activeRef.current = activeId;
  }, [activeId]);

  useEffect(() => {
    if (waitingForHandovers || activeId === null) return undefined;
    let cancelled = false;
    listGaps(activeId)
      .then((items) => {
        if (cancelled) return;
        setLoaded({ handoverId: activeId, gaps: items });
        const linked = requestedGapId ? items.find((gap) => gap.id === requestedGapId) : null;
        if (linked) {
          // Pick the tab that shows the linked gap. Dismissed gaps only appear in All.
          setFilter(linked.status === "dismissed" ? "all" : linked.status);
          setSelectedId(linked.id);
          // In the one-column layout the detail is below the list; move there.
          if (window.matchMedia("(max-width: 900px)").matches) {
            requestAnimationFrame(() => detailHeading.current?.focus());
          }
          return;
        }
        // No link, or the gap isn't in this handover: same as before.
        const first = items.filter((gap) => gap.status === "open").sort(byPriority)[0] ?? null;
        setFilter("open");
        setSelectedId(first?.id ?? [...items].sort(byPriority)[0]?.id ?? null);
      })
      .catch((error) => {
        if (cancelled) return;
        setLoadFailure({
          handoverId: activeId,
          reloadKey,
          message: error.message || "The gaps could not be loaded.",
        });
      });
    return () => {
      cancelled = true;
    };
  }, [activeId, waitingForHandovers, reloadKey, requestedGapId]);

  useEffect(() => {
    if (addOpen) addInput.current?.focus();
  }, [addOpen]);

  useEffect(() => {
    if (editing) answerInput.current?.focus();
  }, [editing]);

  async function handleSignOut() {
    await supabase.auth.signOut();
    navigate("/");
  }

  function selectHandover(nextId) {
    setSearchParams(nextId ? { handover: nextId } : {}, { replace: true });
    setMessage("");
    setAddOpen(false);
  }

  function focusDetail() {
    // Runs after React renders the updated detail panel.
    requestAnimationFrame(() => detailHeading.current?.focus());
  }

  function selectGap(id) {
    setSelectedId(id);
    setMessage("");
    // In the one-column layout the detail is below the list; move there.
    if (window.matchMedia("(max-width: 900px)").matches) focusDetail();
  }

  function changeFilter(next, moveFocus = false) {
    setFilter(next);
    const nextVisible = gaps.filter((gap) => matchesFilter(gap, next)).sort(byPriority);
    if (!nextVisible.some((gap) => gap.id === selectedId)) {
      setSelectedId(nextVisible[0]?.id ?? null);
    }
    if (moveFocus) tabRefs.current[next]?.focus();
  }

  function onTabKeyDown(event) {
    const index = FILTERS.findIndex((item) => item.key === filter);
    let next = null;
    if (event.key === "ArrowRight") next = FILTERS[(index + 1) % FILTERS.length];
    if (event.key === "ArrowLeft") next = FILTERS[(index - 1 + FILTERS.length) % FILTERS.length];
    if (event.key === "Home") next = FILTERS[0];
    if (event.key === "End") next = FILTERS[FILTERS.length - 1];
    if (!next) return;
    event.preventDefault();
    changeFilter(next.key, true);
  }

  function replaceGap(updated) {
    setLoaded((current) =>
      current.handoverId === activeId
        ? { ...current, gaps: current.gaps.some((gap) => gap.id === updated.id)
          ? current.gaps.map((gap) => (gap.id === updated.id ? updated : gap))
          : [...current.gaps, updated] }
        : current,
    );
  }

  async function runAction(kind, action, success) {
    if (busy) return;
    const startedFor = activeId;
    setBusy(kind);
    setActionError("");
    setMessage("");
    try {
      const updated = await action();
      if (startedFor !== activeRef.current) return;
      replaceGap(updated);
      setEditing(false);
      setDraft("");
      setMessage(success);
      focusDetail();
    } catch (error) {
      setActionError(error.message || "Something went wrong. Please try again.");
    } finally {
      setBusy(null);
    }
  }

  function saveAnswer(event) {
    event.preventDefault();
    if (!selected) return;
    if (!draft.trim()) {
      setActionError("Write an answer before saving.");
      answerInput.current?.focus();
      return;
    }
    const wasAnswered = selected.status === "answered";
    runAction(
      "answer",
      () => answerGap(selected.id, draft),
      wasAnswered ? "Answer updated." : "Answer saved. This gap is closed.",
    );
  }

  function dismiss() {
    if (!selected) return;
    runAction(
      "dismiss",
      () => updateGapStatus(selected.id, "dismissed"),
      "Marked as not needed. This gap no longer counts as open.",
    );
  }

  function reopen() {
    if (!selected) return;
    runAction("reopen", () => updateGapStatus(selected.id, "open"), "Gap reopened.");
  }

  function startEdit() {
    setDraft(selected?.answer ?? "");
    setActionError("");
    setEditing(true);
  }

  function cancelEdit() {
    setEditing(false);
    setDraft("");
    setActionError("");
    focusDetail();
  }

  function closeAddForm() {
    setAddOpen(false);
    setNewQuestion("");
    setAddError("");
    addButton.current?.focus();
  }

  async function submitGap(event) {
    event.preventDefault();
    if (busy) return;
    if (!newQuestion.trim()) {
      setAddError("Enter a question.");
      addInput.current?.focus();
      return;
    }
    const startedFor = activeId;
    setBusy("add");
    setAddError("");
    setMessage("");
    try {
      const { gap, merged } = await addGap(activeId, newQuestion);
      if (startedFor !== activeRef.current) return;
      replaceGap(gap);
      setSelectedId(gap.id);
      if (!matchesFilter(gap, filter)) setFilter("all");
      setMessage(
        merged
          ? `This question was already listed, so it now shows ${askedText(gap.times_asked).toLowerCase()}.`
          : "Gap added.",
      );
      setAddOpen(false);
      setNewQuestion("");
      addButton.current?.focus();
    } catch (error) {
      setAddError(error.message || "The gap could not be added.");
      addInput.current?.focus();
    } finally {
      setBusy(null);
    }
  }

  function emptyText() {
    if (noHandovers) return "You don't have any handovers yet.";
    if (handoverState === "error") return "Gaps can't be shown until your handovers load.";
    if (!gaps.length) return "No gaps yet. Questions the guide couldn't answer will show up here.";
    if (filter === "open") return "All gaps are closed.";
    if (filter === "answered") return "No answered gaps yet.";
    return "No gaps yet. Questions the guide couldn't answer will show up here.";
  }

  function renderDetail() {
    if (loading || waitingForHandovers) return <p className="gaps-muted">Loading gaps…</p>;
    if (!selected) {
      return (
        <p className="gaps-muted">
          {gaps.length ? "Select a gap to see the details." : "Nothing to show yet."}
        </p>
      );
    }

    const showEditor = canAnswer && (selected.status === "open" || editing);

    return (
      <>
        <div className="gaps-detail-head">
          <p className="gaps-eyebrow">Gap details</p>
          <StatusPill status={selected.status} />
        </div>
        <h2 ref={detailHeading} tabIndex={-1} className="gaps-detail-title">
          {selected.question}
        </h2>
        <p className="gaps-detail-meta">
          <AskedIcon />
          <span>{askedText(selected.times_asked)}</span>
          <span aria-hidden="true">·</span>
          <span>Last asked <DateText iso={selected.last_asked_at} /></span>
        </p>

        <div className="gaps-detail-body">
          {actionError && (
            <p className="gaps-inline-error" role="alert">{actionError}</p>
          )}

          {showEditor ? (
            <form className="gaps-answer-form" onSubmit={saveAnswer}>
              <label htmlFor="gap-answer">
                {selected.status === "answered" ? "Edit answer" : "Your answer"}
              </label>
              <textarea
                id="gap-answer"
                ref={answerInput}
                rows={8}
                maxLength={5000}
                value={draft}
                disabled={Boolean(busy)}
                aria-describedby="gap-answer-hint"
                placeholder="Explain what the incoming team member needs to know."
                onChange={(event) => setDraft(event.target.value)}
              />
              <small id="gap-answer-hint" className="gaps-muted">
                Avoid personal details such as phone numbers or home addresses.
              </small>
              <div className="cq-actions gaps-actions">
                {selected.status === "open" ? (
                  <button type="button" onClick={dismiss} disabled={Boolean(busy)}>
                    {busy === "dismiss" ? "Saving…" : "Not needed"}
                  </button>
                ) : (
                  <button type="button" onClick={cancelEdit} disabled={Boolean(busy)}>
                    Cancel
                  </button>
                )}
                <button type="submit" className="cq-primary" disabled={Boolean(busy)}>
                  {busy === "answer" ? "Saving…" : "Save answer"}
                </button>
              </div>
            </form>
          ) : selected.status === "answered" ? (
            <div className="gaps-answer">
              <h3>Answer</h3>
              <p className="gaps-answer-text">{selected.answer}</p>
              <p className="gaps-muted">
                Answered <DateText iso={selected.answered_at} />
              </p>
              {canAnswer && (
                <div className="cq-actions gaps-actions">
                  <button type="button" onClick={startEdit} disabled={Boolean(busy)}>
                    Edit answer
                  </button>
                </div>
              )}
            </div>
          ) : selected.status === "dismissed" ? (
            <div className="gaps-answer">
              <p className="gaps-muted">Marked as not needed, so it no longer counts as open.</p>
              {canAnswer && (
                <div className="cq-actions gaps-actions">
                  <button type="button" onClick={reopen} disabled={Boolean(busy)}>
                    {busy === "reopen" ? "Saving…" : "Reopen"}
                  </button>
                </div>
              )}
            </div>
          ) : (
            <div className="gaps-waiting">
              <strong>Waiting for an answer</strong>
              <span>The departing team member will answer this before their last day.</span>
            </div>
          )}
        </div>
      </>
    );
  }

  const progressLabel = `${closedCount} of ${gaps.length} gaps closed`;
  const percentLabel = formatPercent(closedCount, gaps.length);

  return (
    <div className="dash-shell admin-shell cq-shell gaps-shell">
      <nav className="landing-navbar" aria-label="Main" onPointerMove={moveNavbarGlow}>
        <Link className="landing-nav-brand" to="/dashboard" aria-label="Handover Helper dashboard">
          H<span>H</span>
        </Link>
        <div className="landing-nav-group landing-nav-main">
          <NavLink to="/dashboard" className={navClass}>Dashboard</NavLink>
          <NavLink to="/upload" className={navClass}>Upload Files</NavLink>
          <NavLink to="/create-quiz" className={navClass}>Quizzes</NavLink>
          {showAdmin && <NavLink to="/admin" className={navClass}>Admin</NavLink>}
        </div>
        <div className="landing-nav-group landing-nav-account">
          {email && <span className="app-nav-email">{email}</span>}
          <button type="button" className="landing-nav-register" onClick={handleSignOut}>
            Sign out
          </button>
        </div>
      </nav>

      <main className="dash-main admin-main cq-main gaps-main">
        <h1>Close the gaps</h1>
        <p className="dash-sub">Answer the questions the guide couldn't, before the last day.</p>

        <ol className="cq-steps" aria-label="Handover steps">
          <li><Link to="/upload"><span aria-hidden="true">1</span>Gather</Link></li>
          <li><Link to="/learn"><span aria-hidden="true">2</span>Learn</Link></li>
          <li aria-current="step"><span aria-hidden="true">3</span>Close the gaps</li>
        </ol>

        {demo && (
          <p className="admin-sample gaps-sample-note">
            Sample data: the server isn't reachable, so this page shows example gaps from the
            fictional ExampleCorp. Changes stay in this tab and reset when you reload.
          </p>
        )}

        <div className="cq-status" role="status" aria-live="polite">{message}</div>

        {handoverState === "error" && (
          <div className="notice notice-error" role="alert">{handoversError}</div>
        )}

        {loadError && (
          <div className="notice notice-error" role="alert">
            {loadError}{" "}
            <button type="button" onClick={() => setReloadKey((key) => key + 1)}>Try again</button>
          </div>
        )}

        <section className="gaps-workspace" aria-label="Close the gaps workspace">
          <div className="gaps-overview">
            <div className="gaps-handover">
              <label htmlFor="gaps-handover">Handover</label>
              <select
                id="gaps-handover"
                value={demo ? DEMO_HANDOVER_ID : handover?.id ?? ""}
                disabled={Boolean(busy) || handoverState !== "ready" || noHandovers}
                onChange={(event) => selectHandover(event.target.value)}
              >
                {handoverState === "loading" && <option value="">Loading handovers…</option>}
                {demo && <option value={DEMO_HANDOVER_ID}>Demo handover</option>}
                {(noHandovers || handoverState === "error") && <option value="">No handovers</option>}
                {handovers.map((item) => (
                  <option key={item.id} value={item.id}>{item.project_name}</option>
                ))}
              </select>
              {demo && (
                <small className="gaps-muted">The server isn't reachable, so the demo handover is shown.</small>
              )}
              {handoverState === "ready" && requestedId && !requestedHandover && handover && (
                <small className="gaps-muted">That handover isn't available to you, so the first one is shown.</small>
              )}
              {handover && !demo && !canAnswer && (
                <small className="gaps-muted">You can read answers. Only the departing team member can answer gaps.</small>
              )}
            </div>

            <div className="gaps-progress">
              <p className="gaps-progress-label" id="gaps-progress-label">Handover progress</p>
              <div className="gaps-progress-figures">
                <strong className="gaps-percent">{percentLabel}</strong>
                <span className="gaps-progress-count">{progressLabel}</span>
              </div>
              <progress
                max={Math.max(gaps.length, 1)}
                value={closedCount}
                aria-labelledby="gaps-progress-label"
                aria-valuetext={`${percentLabel}, ${progressLabel}`}
              >
                {progressLabel}
              </progress>
              <ul className="gaps-legend" aria-label="Gaps by status">
                <li><span className="gaps-dot gaps-dot-open" aria-hidden="true" />{openCount} open</li>
                <li><span className="gaps-dot gaps-dot-answered" aria-hidden="true" />{answeredCount} answered</li>
                <li><span className="gaps-dot gaps-dot-dismissed" aria-hidden="true" />{dismissedCount} not needed</li>
              </ul>
            </div>
          </div>

          <div className="gaps-layout">
            <section className="gaps-list-pane" aria-labelledby="gaps-list-title">
              <div className="gaps-list-head">
                <h2 id="gaps-list-title">Gaps</h2>
                {canAdd && (
                  <button
                    type="button"
                    ref={addButton}
                    aria-expanded={addOpen}
                    aria-controls="gaps-add-form"
                    disabled={loading || waitingForHandovers}
                    onClick={() => (addOpen ? closeAddForm() : setAddOpen(true))}
                  >
                    + Add gap
                  </button>
                )}
              </div>

              {addOpen && (
                <form
                  id="gaps-add-form"
                  className="gaps-add-form"
                  onSubmit={submitGap}
                  onKeyDown={(event) => {
                    if (event.key === "Escape") closeAddForm();
                  }}
                >
                  <label htmlFor="gaps-new-question">Question the guide couldn't answer</label>
                  <input
                    id="gaps-new-question"
                    ref={addInput}
                    value={newQuestion}
                    maxLength={500}
                    disabled={busy === "add"}
                    aria-invalid={Boolean(addError)}
                    aria-describedby={addError ? "gaps-add-error" : undefined}
                    placeholder="e.g. Who signs off on the monthly report?"
                    onChange={(event) => setNewQuestion(event.target.value)}
                  />
                  {addError && (
                    <p id="gaps-add-error" className="gaps-inline-error" role="alert">{addError}</p>
                  )}
                  <div className="cq-actions gaps-actions">
                    <button type="button" onClick={closeAddForm} disabled={busy === "add"}>
                      Cancel
                    </button>
                    <button type="submit" className="cq-primary" disabled={busy === "add"}>
                      {busy === "add" ? "Adding…" : "Add gap"}
                    </button>
                  </div>
                </form>
              )}

              <div className="gaps-tabs" role="tablist" aria-label="Filter gaps">
                {FILTERS.map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    role="tab"
                    id={`gaps-tab-${item.key}`}
                    ref={(node) => { tabRefs.current[item.key] = node; }}
                    aria-selected={filter === item.key}
                    aria-controls="gaps-tabpanel"
                    tabIndex={filter === item.key ? 0 : -1}
                    onClick={() => changeFilter(item.key)}
                    onKeyDown={onTabKeyDown}
                  >
                    {item.label}<span className="gaps-tab-count">{counts[item.key]}</span>
                  </button>
                ))}
              </div>

              <div
                id="gaps-tabpanel"
                role="tabpanel"
                aria-labelledby={`gaps-tab-${filter}`}
                aria-busy={loading || waitingForHandovers}
              >
                {loading || waitingForHandovers ? (
                  <p className="gaps-muted">Loading gaps…</p>
                ) : visible.length === 0 ? (
                  <p className="gaps-empty">{emptyText()}</p>
                ) : (
                  <ul className="gaps-list">
                    {visible.map((gap) => (
                      <li key={gap.id}>
                        <button
                          type="button"
                          className="gaps-item"
                          aria-pressed={gap.id === selectedId}
                          onClick={() => selectGap(gap.id)}
                        >
                          <span className="gaps-item-text">
                            <span className="gaps-item-question">{gap.question}</span>
                            <span className="gaps-item-meta">
                              <span>{askedText(gap.times_asked)}</span>
                              {filter !== "open" && <StatusPill status={gap.status} />}
                            </span>
                          </span>
                          <ChevronRightIcon />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </section>

            <section className="gaps-detail-pane" aria-label="Selected gap">
              {renderDetail()}
            </section>
          </div>
        </section>
      </main>
    </div>
  );
}
