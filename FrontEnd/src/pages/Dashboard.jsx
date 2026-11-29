import { useEffect, useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { supabase } from "../lib/supabaseClient.js";
import { useRole } from "../lib/useRole.js";
import { canAccessAdmin } from "../lib/roles.js";
import { handoverApi } from "../lib/handoverApi.js";
// NEW: the helper that asks the backend for a handover's quizzes.
import { listQuizzes } from "../lib/quizApi.js";
import "../styles/dashboard.css";
import "../styles/admin.css";

const SECTIONS = [
  {
    title: "Upload files",
    text: "Add handover documents to your workspace.",
    to: "/upload",
  },
  {
    title: "Quizzes",
    text: "Create a knowledge check from uploaded material.",
    to: "/create-quiz",
  },
  { title: "Admin", text: "Manage users, approvals and handovers.", to: "/admin" },
];

// NEW: turns a status like "in_review" into "In review" for display.
function readableStatus(status) {
  if (!status) return "Unknown";
  const words = status.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export default function Dashboard() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [handovers, setHandovers] = useState(null);
  const [handoverError, setHandoverError] = useState("");
  // NEW: the quizzes to show, and a message if some couldn't load.
  const [quizzes, setQuizzes] = useState(null);
  const [quizError, setQuizError] = useState("");
  const { role, isDeparting } = useRole();
  const showAdmin = canAccessAdmin(role, isDeparting);

  useEffect(() => {
    const controller = new AbortController();
    async function loadDashboard() {
      const { data } = await supabase.auth.getUser();
      if (controller.signal.aborted || !data.user) return;
      setEmail(data.user.email ?? "");
      let projects;
      try {
        projects = await handoverApi("/handovers", { signal: controller.signal });
        if (!controller.signal.aborted) setHandovers(projects);
      } catch {
        if (!controller.signal.aborted) setHandoverError("Couldn’t load your handovers.");
        return;
      }

      // NEW: ask for the quizzes on every handover at the same time.
      // allSettled means one handover failing doesn't hide the others.
      const results = await Promise.allSettled(
        projects.map((project) => listQuizzes(project.id, { signal: controller.signal }))
      );
      if (controller.signal.aborted) return;

      const found = [];
      let anyFailed = false;
      results.forEach((result, index) => {
        if (result.status !== "fulfilled") {
          // 404 means this person isn't allowed to see quizzes on this handover yet.
          // Skip it quietly instead of showing an error.
          if (result.reason?.status !== 404) anyFailed = true;
          return;
        }
        // Label each quiz with the handover it belongs to.
        for (const quiz of result.value) {
          found.push({ ...quiz, project_name: projects[index].project_name });
        }
      });

      // Newest first, so the quiz someone was just working on is at the top.
      found.sort((a, b) =>
        String(b.updated_at ?? b.created_at ?? "").localeCompare(
          String(a.updated_at ?? a.created_at ?? "")
        )
      );
      setQuizzes(found);
      if (anyFailed) setQuizError("Some quizzes couldn’t be loaded. Try refreshing the page.");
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
      <header className="dash-top">
        <div className="dash-brand">
          <span className="dash-mark" aria-hidden="true" />
          Handover Helper
        </div>
        <nav className="admin-nav" aria-label="Main">
          <button type="button" className="active">Dashboard</button>
          {showAdmin && (
            <button type="button" onClick={() => navigate("/admin")}>Admin</button>
          )}
        </nav>
        <div className="dash-user">
          <span>{email}</span>
          <button type="button" className="dash-btn" onClick={handleSignOut}>
            Sign out
          </button>
        </div>
      </header>

      <main className="dash-main admin-main">
        <h1>Dashboard</h1>
        <p className="dash-sub">Welcome back{email ? `, ${email}` : ""}.</p>

        <div className="dash-grid">
          {SECTIONS.filter((s) => s.to !== "/admin" || showAdmin).map((s) =>
            s.to ? (
              <Link key={s.title} to={s.to} className="dash-card dash-card-link">
                <h2>{s.title}</h2>
                <p>{s.text}</p>
                <span className="dash-tag">Open →</span>
              </Link>
            ) : (
              <section key={s.title} className="dash-card">
                <h2>{s.title}</h2>
                <p>{s.text}</p>
                <span className="dash-tag">Coming soon</span>
              </section>
            )
          )}
        </div>
        {(handovers || handoverError) && (
          <section className="dash-handover-links" aria-labelledby="my-handovers-title">
            <h2 id="my-handovers-title">My handovers</h2>
            {handoverError && <p role="status">{handoverError}</p>}
            {handovers?.length === 0 && <p>No handovers are assigned to your account.</p>}
            {handovers?.length > 0 && <ul>
              {handovers.map(({ id, project_name }) => (
                <li key={id}><Link to={`/handovers/${id}`}>{project_name}</Link></li>
              ))}
            </ul>}
          </section>
        )}

        {/* NEW: the quizzes this person has made, across all their handovers. */}
        {(quizzes || quizError) && (
          <section className="dash-handover-links" aria-labelledby="my-quizzes-title">
            <h2 id="my-quizzes-title">My quizzes</h2>
            {quizError && <p role="status">{quizError}</p>}
            {quizzes?.length === 0 && !quizError && (
              <p>
                You haven’t made any quizzes yet.{" "}
                <Link to="/create-quiz">Create one</Link>
              </p>
            )}
            {quizzes?.length > 0 && <ul>
              {quizzes.map((quiz) => (
                <li key={quiz.id}>
                  <strong>{quiz.title || "Untitled quiz"}</strong>
                  {" · "}{quiz.project_name}
                  {" · "}{readableStatus(quiz.status)}
                  {quiz.question_count != null && ` · ${quiz.question_count} questions`}
                </li>
              ))}
            </ul>}
          </section>
        )}
      </main>
    </div>
  );
}