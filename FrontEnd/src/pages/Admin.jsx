import { HandoverNavbar } from "../components/HandoverPageChrome.jsx";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { supabase } from "../lib/supabaseClient.js";
import { handoverApi } from "../lib/handoverApi.js";
import { useRole } from "../lib/useRole.js";
import {
  answerGap,
  closeGapsLink,
  listAllGaps,
  updateGapStatus,
} from "../lib/gapsApi.js";
import { ROLES, ADMIN_ROLES } from "../lib/roles.js";
import "../styles/admin.css";
import "../styles/landing.css";

const TABS = [
  "Overview",
  "Users & Access",
  "Review & Approval",
  "Knowledge Gaps",
  "Decision Log",
  "Activity",
];
const MANAGER_TABS = ["Users & Access", "Activity"];
const ROLE_OPTIONS = Object.values(ROLES);
const DONE_STATUSES = ["complete", "completed", "done", "closed"];

const lower = (value) => (value ?? "").toLowerCase();
const isDone = (status) => DONE_STATUSES.includes(lower(status));

function statusClass(status) {
  const s = lower(status);
  if (isDone(s) || s === "approved") return "pill-green";
  if (s.includes("review")) return "pill-purple";
  if (s.includes("block") || s.includes("risk")) return "pill-red";
  return "pill-blue";
}

function describeEntry(entry) {
  if (entry.action === "role_changed") {
    return `Changed the role of ${entry.target_label ?? "a user"} from ${entry.details?.from ?? "?"} to ${entry.details?.to ?? "?"}`;
  }
  const label = entry.action.replace(/_/g, " ");
  return entry.target_label ? `${label} · ${entry.target_label}` : label;
}

function formatDecisionDate(value) {
  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export default function Admin() {
  const navigate = useNavigate();
  const { status, user, role: myRole } = useRole();
  const email = user?.email ?? "";
  const canSeeUsers = ADMIN_ROLES.includes(myRole);
  const canEditRoles = myRole === ROLES.ADMIN;
  // Only admins may approve or reject guides. Managers can look and open the handover.
  const canReview = myRole === ROLES.ADMIN;

  const [tab, setTab] = useState(TABS[0]);
  const [handovers, setHandovers] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [profiles, setProfiles] = useState([]);
  const [auditRows, setAuditRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [notice, setNotice] = useState("");
  // Guides waiting for review, from the backend. null while loading.
  const [reviews, setReviews] = useState(null);
  const [reviewsError, setReviewsError] = useState("");
  const [reviewComments, setReviewComments] = useState({});
  const [reviewBusy, setReviewBusy] = useState(null);
  const [reviewResult, setReviewResult] = useState(null);
  // Knowledge gaps from the backend. null while loading.
  const [gapData, setGapData] = useState(null);
  const [gapsError, setGapsError] = useState("");
  const [gapFilter, setGapFilter] = useState("open");
  const [gapAnswers, setGapAnswers] = useState({});
  const [gapBusy, setGapBusy] = useState(null);
  const [gapResult, setGapResult] = useState(null);
  const [gapReload, setGapReload] = useState(0);
  // Decisions from the backend. null while loading.
  const [decisions, setDecisions] = useState(null);
  const [decisionsError, setDecisionsError] = useState("");

  async function fetchAudit() {
    const { data, error } = await supabase
      .from("audit_log")
      .select("id, created_at, actor_email, action, target_label, details")
      .order("created_at", { ascending: false })
      .limit(50);
    if (error) setLoadError(error.message);
    else setAuditRows(data ?? []);
  }

  useEffect(() => {
    if (status !== "ready") return;
    let cancelled = false;

    async function load() {
      setLoading(true);
      setLoadError("");
      const [h, d, p, a] = await Promise.all([
        supabase
          .from("handovers")
          .select(
            "id, project_name, departing_employee, incoming_employee, status, created_at",
          )
          .order("created_at", { ascending: false }),
        supabase.from("documents").select("id, handover_id, status"),
        canSeeUsers
          ? supabase
              .from("profiles")
              .select("id, email, full_name, role")
              .order("email")
          : Promise.resolve({ data: [], error: null }),
        canSeeUsers
          ? supabase
              .from("audit_log")
              .select(
                "id, created_at, actor_email, action, target_label, details",
              )
              .order("created_at", { ascending: false })
              .limit(50)
          : Promise.resolve({ data: [], error: null }),
      ]);
      if (cancelled) return;

      const firstError = h.error || d.error || p.error || a.error;
      if (firstError) setLoadError(firstError.message);
      setHandovers(h.data ?? []);
      setDocuments(d.data ?? []);
      setProfiles(p.data ?? []);
      setAuditRows(a.data ?? []);
      setLoading(false);
    }

    load();
    return () => {
      cancelled = true;
    };
  }, [status, canSeeUsers]);

  useEffect(() => {
    if (status !== "ready") return undefined;
    const controller = new AbortController();
    handoverApi("/admin/decisions", { signal: controller.signal })
      .then((rows) => {
        setDecisions(rows);
        setDecisionsError("");
      })
      .catch((failure) => {
        if (controller.signal.aborted) return;
        setDecisions([]);
        setDecisionsError(failure.message);
      });
    return () => controller.abort();
  }, [status]);

  useEffect(() => {
    if (status !== "ready") return undefined;
    const controller = new AbortController();
    handoverApi("/admin/reviews", { signal: controller.signal })
      .then((rows) => {
        setReviews(rows);
        setReviewsError("");
      })
      .catch((failure) => {
        if (controller.signal.aborted) return;
        setReviews([]);
        setReviewsError(failure.message);
      });
    return () => controller.abort();
  }, [status]);

  useEffect(() => {
    if (status !== "ready") return undefined;
    const controller = new AbortController();
    listAllGaps(gapFilter, { limit: 100, signal: controller.signal })
      .then((data) => {
        setGapData(data);
        setGapsError("");
      })
      .catch((failure) => {
        if (controller.signal.aborted) return;
        setGapData({ gaps: [], counts: { open: 0, answered: 0, dismissed: 0 } });
        setGapsError(failure.message);
      });
    return () => controller.abort();
  }, [status, gapFilter, gapReload]);

  async function handleSignOut() {
    await supabase.auth.signOut();
    navigate("/");
  }

  async function changeRole(id, newRole) {
    const previous = profiles;
    setNotice("");
    setProfiles((list) =>
      list.map((p) => (p.id === id ? { ...p, role: newRole } : p)),
    );

    const { data, error } = await supabase
      .from("profiles")
      .update({ role: newRole })
      .eq("id", id)
      .select("id");

    if (error || !data || data.length === 0) {
      setProfiles(previous);
      setNotice(
        error
          ? `Could not change role: ${error.message}`
          : "Could not change role. You may not have permission.",
      );
    } else {
      setNotice("Role updated.");
      fetchAudit();
    }
  }

  async function reviewGuide(review, outcome) {
    const comment = (reviewComments[review.handover_id] ?? "").trim();
    setReviewBusy(review.handover_id);
    setReviewResult(null);
    try {
      await handoverApi(`/handovers/${review.handover_id}/guide/review`, {
        method: "POST",
        body: { revision: review.revision, outcome, comment },
      });
      setReviews((current) =>
        current.filter((item) => item.handover_id !== review.handover_id),
      );
      setReviewResult({
        error: false,
        text:
          outcome === "approved"
            ? `Approved the guide for ${review.project}.`
            : `Requested changes on the guide for ${review.project}.`,
      });
    } catch (failure) {
      setReviewResult({ error: true, text: failure.message });
    } finally {
      setReviewBusy(null);
    }
  }

  async function saveGapAnswer(gap) {
    const answer = (gapAnswers[gap.id] ?? "").trim();
    if (!answer) return;
    setGapBusy(gap.id);
    setGapResult(null);
    try {
      await answerGap(gap.id, answer);
      setGapAnswers((current) => ({ ...current, [gap.id]: "" }));
      setGapResult({ error: false, text: "Answer saved." });
      setGapReload((n) => n + 1);
    } catch (failure) {
      setGapResult({ error: true, text: failure.message });
    } finally {
      setGapBusy(null);
    }
  }

  async function changeGapStatus(gap, nextStatus) {
    setGapBusy(gap.id);
    setGapResult(null);
    try {
      await updateGapStatus(gap.id, nextStatus);
      setGapResult({
        error: false,
        text: nextStatus === "dismissed" ? "Question dismissed." : "Question reopened.",
      });
      setGapReload((n) => n + 1);
    } catch (failure) {
      setGapResult({ error: true, text: failure.message });
    } finally {
      setGapBusy(null);
    }
  }

  // Progress = approved documents / all documents for that handover.
  const rows = useMemo(
    () =>
      handovers.map((h) => {
        const docs = documents.filter((d) => d.handover_id === h.id);
        const approved = docs.filter(
          (d) => lower(d.status) === "approved",
        ).length;
        const progress = docs.length
          ? Math.round((approved / docs.length) * 100)
          : 0;
        return { ...h, docCount: docs.length, approved, progress };
      }),
    [handovers, documents],
  );

  const activeCount = rows.filter((r) => !isDone(r.status)).length;
  const avgProgress = rows.length
    ? Math.round(rows.reduce((sum, r) => sum + r.progress, 0) / rows.length)
    : 0;
  const inReviewCount = documents.filter((d) =>
    lower(d.status).includes("review"),
  ).length;
  const pendingReviews = reviews?.length ?? 0;
  const tabs = TABS.filter((t) => !MANAGER_TABS.includes(t) || canSeeUsers);

  return (
    <div className="dash-shell admin-shell">
      <HandoverNavbar showAdmin={true} email={email} onSignOut={handleSignOut} />

      <main className="dash-main admin-main">
        <h1>Admin</h1>
        <p className="dash-sub">Manage handovers, people and approvals.</p>

        <div className="admin-tabs" role="tablist">
          {tabs.map((t) => (
            <button
              key={t}
              role="tab"
              aria-selected={tab === t}
              className={tab === t ? "admin-tab active" : "admin-tab"}
              onClick={() => setTab(t)}
            >
              {t}
              {t === "Review & Approval" && pendingReviews > 0 && (
                <span className="badge">{pendingReviews}</span>
              )}
            </button>
          ))}
        </div>

        {loadError && (
          <div className="notice notice-error" role="alert">
            Some data could not be loaded: {loadError}. This is usually a
            Supabase permission (RLS) setting.
          </div>
        )}

        {tab === "Overview" && (
          <>
            <div className="stat-row">
              <div className="stat">
                <span>{activeCount}</span>Active handovers
              </div>
              <div className="stat">
                <span>{avgProgress}%</span>Average progress
              </div>
              <div className="stat">
                <span>{inReviewCount}</span>Documents in review
              </div>
              <div className="stat">
                <span>{canSeeUsers ? profiles.length : "—"}</span>Team members
              </div>
            </div>

            {loading ? (
              <p className="admin-loading">Loading handovers…</p>
            ) : rows.length === 0 ? (
              <div className="list">
                <p className="empty">No handovers yet.</p>
              </div>
            ) : (
              <div className="dash-grid">
                {rows.map((p) => (
                  <section key={p.id} className="dash-card">
                    <div className="card-head">
                      <h2>
                        <Link
                          className="admin-handover-link"
                          to={`/handovers/${p.id}`}
                        >
                          {p.project_name || "Untitled project"}
                        </Link>
                      </h2>
                      <span className={`pill ${statusClass(p.status)}`}>
                        {(p.status || "no status").replace(/[_-]+/g, " ")}
                      </span>
                    </div>
                    <p>
                      {p.departing_employee || "—"} →{" "}
                      {p.incoming_employee || "—"}
                    </p>
                    <div
                      className="progress"
                      role="progressbar"
                      aria-valuenow={p.progress}
                      aria-valuemin={0}
                      aria-valuemax={100}
                    >
                      <div
                        className="progress-fill"
                        style={{ width: `${p.progress}%` }}
                      />
                    </div>
                    <small className="progress-label">
                      {p.docCount
                        ? `${p.progress}% · ${p.approved} of ${p.docCount} documents approved`
                        : "No documents uploaded yet"}
                    </small>
                  </section>
                ))}
              </div>
            )}
          </>
        )}

        {tab === "Users & Access" && canSeeUsers && (
          <>
            {notice && (
              <div className="notice" role="status">
                {notice}
              </div>
            )}
            <div className="table-card">
              <table>
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Email</th>
                    <th>Role</th>
                  </tr>
                </thead>
                <tbody>
                  {profiles.map((u) => (
                    <tr key={u.id}>
                      <td>{u.full_name || "—"}</td>
                      <td>
                        <a href={`mailto:${u.email}`}>{u.email}</a>
                      </td>
                      <td>
                        <select
                          value={u.role ?? ""}
                          disabled={!canEditRoles || u.id === user?.id}
                          title={
                            u.id === user?.id
                              ? "You can't change your own role"
                              : canEditRoles
                                ? ""
                                : "Only admins can change roles"
                          }
                          onChange={(e) => changeRole(u.id, e.target.value)}
                        >
                          {ROLE_OPTIONS.map((r) => (
                            <option key={r} value={r}>
                              {r}
                            </option>
                          ))}
                        </select>
                      </td>
                    </tr>
                  ))}
                  {!loading && profiles.length === 0 && (
                    <tr>
                      <td colSpan={3} className="empty">
                        No users found.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
              {!canEditRoles && (
                <p className="table-note">Only admins can change roles.</p>
              )}
            </div>
          </>
        )}

        {tab === "Review & Approval" && (
          <>
            {reviewResult && (
              <div
                className={
                  reviewResult.error ? "notice notice-error" : "notice"
                }
                role={reviewResult.error ? "alert" : "status"}
              >
                {reviewResult.text}
              </div>
            )}
            {reviewsError && (
              <div className="notice notice-error" role="alert">
                Reviews could not be loaded: {reviewsError}
              </div>
            )}
            {reviews === null && (
              <p className="admin-loading">Loading reviews…</p>
            )}
            {reviews?.length === 0 && !reviewsError && (
              <div className="list">
                <p className="empty">
                  Nothing is waiting for review. Nice work.
                </p>
              </div>
            )}
            {reviews?.length > 0 && (
              <div className="list">
                {reviews.map((r) => {
                  const mine =
                    Boolean(user?.id) && r.submitted_by_id === user.id;
                  const busyHere = reviewBusy === r.handover_id;
                  const comment = reviewComments[r.handover_id] ?? "";
                  return (
                    <div key={r.handover_id} className="list-item">
                      <div>
                        <strong>{r.project}</strong>
                        <p>Handover guide · submitted by {r.by}</p>
                        <span className="pill pill-purple">
                          Revision {r.revision} · waiting for review
                        </span>
                        {canReview && !mine && (
                          <input
                            className="review-comment"
                            value={comment}
                            maxLength={10000}
                            disabled={busyHere}
                            placeholder="Comment (required to reject)"
                            aria-label={`Review comment for ${r.project}`}
                            onChange={(event) =>
                              setReviewComments((current) => ({
                                ...current,
                                [r.handover_id]: event.target.value,
                              }))
                            }
                          />
                        )}
                      </div>
                      <div className="actions">
                        {canReview && mine && (
                          <small>
                            You submitted this guide, so someone else needs to
                            review it.
                          </small>
                        )}
                        {canReview && !mine && (
                          <>
                            <button
                              className="btn-solid"
                              disabled={Boolean(reviewBusy)}
                              onClick={() => reviewGuide(r, "approved")}
                            >
                              {busyHere ? "Working…" : "Approve"}
                            </button>
                            <button
                              className="dash-btn small"
                              disabled={Boolean(reviewBusy) || !comment.trim()}
                              onClick={() =>
                                reviewGuide(r, "changes_requested")
                              }
                            >
                              Reject
                            </button>
                          </>
                        )}
                        <Link
                          className="dash-btn small"
                          to={`/handovers/${r.handover_id}`}
                        >
                          Open
                        </Link>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}

        {tab === "Knowledge Gaps" && (
          <>
            {gapResult && (
              <div
                className={gapResult.error ? "notice notice-error" : "notice"}
                role={gapResult.error ? "alert" : "status"}
              >
                {gapResult.text}
              </div>
            )}
            {gapsError && (
              <div className="notice notice-error" role="alert">
                Knowledge gaps could not be loaded: {gapsError}
              </div>
            )}
            <div className="gap-filters" role="tablist" aria-label="Gap status">
              {["open", "answered", "dismissed"].map((key) => (
                <button
                  key={key}
                  role="tab"
                  aria-selected={gapFilter === key}
                  className={
                    gapFilter === key ? "dash-btn small gap-on" : "dash-btn small"
                  }
                  onClick={() => {
                    setGapFilter(key);
                    setGapData(null);
                    setGapResult(null);
                  }}
                >
                  {key.charAt(0).toUpperCase() + key.slice(1)}
                  {gapData ? ` (${gapData.counts[key] ?? 0})` : ""}
                </button>
              ))}
            </div>
            {gapData === null && <p className="admin-loading">Loading gaps…</p>}
            {gapData?.gaps.length === 0 && !gapsError && (
              <div className="list">
                <p className="empty">
                  {gapFilter === "open"
                    ? "No open gaps. Nice work."
                    : `No ${gapFilter} questions.`}
                </p>
              </div>
            )}
            {gapData?.gaps.length > 0 && (
              <div className="list">
                {gapData.gaps.map((g) => {
                  const busyHere = gapBusy === g.id;
                  const draft = gapAnswers[g.id] ?? "";
                  return (
                    <div key={g.id} className="list-item">
                      <div>
                        <strong>{g.question}</strong>
                        <p>
                          {g.project_name} · asked {g.times_asked}{" "}
                          {g.times_asked === 1 ? "time" : "times"} in Q&amp;A chat
                        </p>
                        {g.status === "answered" && g.answer && (
                          <p className="gap-answer">
                            <b>Answer:</b> {g.answer}
                          </p>
                        )}
                        {canReview && g.status === "open" && (
                          <>
                            <textarea
                              className="review-comment gap-textarea"
                              rows={2}
                              value={draft}
                              maxLength={5000}
                              disabled={busyHere}
                              placeholder="Type the answer for the incoming employee"
                              aria-label={`Answer for ${g.question}`}
                              onChange={(event) =>
                                setGapAnswers((current) => ({
                                  ...current,
                                  [g.id]: event.target.value,
                                }))
                              }
                            />
                          </>
                        )}
                      </div>
                      <div className="actions">
                        {canReview && g.status === "open" && (
                          <>
                            <button
                              className="btn-solid"
                              disabled={Boolean(gapBusy) || !draft.trim()}
                              onClick={() => saveGapAnswer(g)}
                            >
                              {busyHere ? "Saving…" : "Save answer"}
                            </button>
                            <button
                              className="dash-btn small"
                              disabled={Boolean(gapBusy)}
                              onClick={() => changeGapStatus(g, "dismissed")}
                            >
                              Dismiss
                            </button>
                          </>
                        )}
                        {canReview && g.status === "dismissed" && (
                          <button
                            className="dash-btn small"
                            disabled={Boolean(gapBusy)}
                            onClick={() => changeGapStatus(g, "open")}
                          >
                            Reopen
                          </button>
                        )}
                        <Link className="dash-btn small" to={closeGapsLink(g)}>
                          Open
                        </Link>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}

        {tab === "Decision Log" && (
          <>
            {decisionsError && (
              <div className="notice notice-error" role="alert">
                Decisions could not be loaded: {decisionsError}
              </div>
            )}
            {decisions === null && (
              <p className="admin-loading">Loading decisions…</p>
            )}
            {decisions?.length === 0 && !decisionsError && (
              <div className="list">
                <p className="empty">
                  No decisions recorded yet. They appear here when someone
                  records one on a handover page.
                </p>
              </div>
            )}
            <div className="timeline">
              {(decisions ?? []).map((d) => (
                <div key={d.id} className="timeline-item">
                  <span className="timeline-date">
                    {formatDecisionDate(d.date)}
                  </span>
                  <div>
                    <strong>{d.title}</strong>
                    <p>
                      {d.project} · {d.by}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          </>
        )}

        {tab === "Activity" && canSeeUsers && (
          <div className="table-card">
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Who</th>
                  <th>What</th>
                </tr>
              </thead>
              <tbody>
                {auditRows.map((e) => (
                  <tr key={e.id}>
                    <td>{new Date(e.created_at).toLocaleString()}</td>
                    <td>{e.actor_email || "—"}</td>
                    <td>{describeEntry(e)}</td>
                  </tr>
                ))}
                {!loading && auditRows.length === 0 && (
                  <tr>
                    <td colSpan={3} className="empty">
                      No activity yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
            <p className="table-note">
              Entries are written automatically by the database and can&apos;t
              be edited or deleted.
            </p>
          </div>
        )}
      </main>
    </div>
  );
}