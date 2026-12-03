import { useEffect, useState } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { supabase } from "../lib/supabaseClient.js";
import { handoverApi } from "../lib/handoverApi.js";
import { useRole } from "../lib/useRole.js";
import { canAccessAdmin } from "../lib/roles.js";
import "../styles/landing.css";
import "../styles/dashboard.css";
import "../styles/admin.css";

const DRAFT_KEY = "handover-helper-quiz-draft";

// Lists the quiz draft saved by the Create Quiz page in this browser.
// TODO: replace with a call to the quiz API once that endpoint is merged.
function readQuizzes() {
  try {
    const draft = JSON.parse(localStorage.getItem(DRAFT_KEY) ?? "null");
    if (!draft || !Array.isArray(draft.questions) || draft.questions.length === 0) {
      return [];
    }
    return [
      {
        id: "draft",
        title: draft.title || "Untitled quiz",
        questionCount: draft.questions.length,
        status: "Draft",
      },
    ];
  } catch {
    return [];
  }
}

function moveNavbarGlow(event) {
  if (event.pointerType !== "mouse") return;
  const bounds = event.currentTarget.getBoundingClientRect();
  event.currentTarget.style.setProperty("--glow-x", `${event.clientX - bounds.left}px`);
  event.currentTarget.style.setProperty("--glow-y", `${event.clientY - bounds.top}px`);
}

const navClass = ({ isActive }) => (isActive ? "is-active" : undefined);

export default function Dashboard() {
  const navigate = useNavigate();
  const { role, isDeparting } = useRole();
  const showAdmin = canAccessAdmin(role, isDeparting);
  const [email, setEmail] = useState("");
  const [handovers, setHandovers] = useState(null);
  const [handoverError, setHandoverError] = useState("");
  const [quizzes] = useState(readQuizzes);

  useEffect(() => {
    const controller = new AbortController();
    async function loadDashboard() {
      const { data } = await supabase.auth.getUser();
      if (controller.signal.aborted || !data.user) return;
      setEmail(data.user.email ?? "");
      try {
        const projects = await handoverApi("/handovers", { signal: controller.signal });
        if (!controller.signal.aborted) setHandovers(projects);
      } catch {
        if (!controller.signal.aborted) setHandoverError("Couldn’t load your handovers.");
      }
    }
    loadDashboard();
    return () => controller.abort();
  }, []);

  async function handleSignOut() {
    await supabase.auth.signOut();
    navigate("/");
  }

  return (
    <div className="dash-shell admin-shell">
      <nav className="landing-navbar" aria-label="Main" onPointerMove={moveNavbarGlow}>
        <Link className="landing-nav-brand" to="/dashboard" aria-label="Handover Helper dashboard">
          H<span>H</span>
        </Link>
        <div className="landing-nav-group landing-nav-main">
          <NavLink to="/dashboard" className={navClass}>Dashboard</NavLink>
          <NavLink to="/upload" className={navClass}>Upload Files</NavLink>
          <NavLink to="/learn" className={navClass}>Learn</NavLink>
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

      <main className="dash-main admin-main">
        <h1>Dashboard</h1>
        <p className="dash-sub">Welcome back{email ? `, ${email}` : ""}.</p>

        <section className="dash-section" aria-labelledby="current-quizzes-title">
          <div className="dash-section-head">
            <h2 id="current-quizzes-title" className="dash-section-title">Current Quizzes</h2>
            <Link to="/create-quiz" className="dash-section-link">Create a quiz →</Link>
          </div>
          {quizzes.length === 0 ? (
            <div className="dash-card dash-empty">
              <p>No quizzes yet. Create one from your uploaded material.</p>
            </div>
          ) : (
            <div className="dash-grid">
              {quizzes.map((quiz) => (
                <Link key={quiz.id} to="/create-quiz" className="dash-card dash-card-link">
                  <h2>{quiz.title}</h2>
                  <p>{quiz.questionCount} questions</p>
                  <span className="dash-tag">{quiz.status}</span>
                </Link>
              ))}
            </div>
          )}
        </section>

        <section className="dash-section" aria-labelledby="my-handovers-title">
          <div className="dash-section-head">
            <h2 id="my-handovers-title" className="dash-section-title">My Handovers</h2>
          </div>
          {handoverError && (
            <div className="dash-card dash-empty" role="status"><p>{handoverError}</p></div>
          )}
          {!handoverError && handovers === null && (
            <div className="dash-card dash-empty"><p>Loading your handovers…</p></div>
          )}
          {handovers?.length === 0 && (
            <div className="dash-card dash-empty">
              <p>No handovers are assigned to your account.</p>
            </div>
          )}
          {handovers?.length > 0 && (
            <div className="dash-grid">
              {handovers.map(({ id, project_name, can_write }) => (
                <Link key={id} to={`/handovers/${id}`} className="dash-card dash-card-link">
                  <h2>{project_name}</h2>
                  <p>Open the guide, decisions and review for this handover.</p>
                  <span className="dash-tag">{can_write ? "Open →" : "Read-only →"}</span>
                </Link>
              ))}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}