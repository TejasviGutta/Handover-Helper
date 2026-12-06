import { HandoverNavbar } from "../components/HandoverPageChrome.jsx";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { supabase } from "../lib/supabaseClient.js";
import { handoverApi } from "../lib/handoverApi.js";
// The helper that asks the backend for a handover's quizzes.
import { listQuizzes } from "../lib/quizApi.js";
import { useRole } from "../lib/useRole.js";
import { canAccessAdmin, canAuthorQuizzes } from "../lib/roles.js";
import "../styles/landing.css";
import "../styles/dashboard.css";
import "../styles/admin.css";

// Turns a status like "in_review" into "In review" for display.
function readableStatus(status) {
  if (!status) return "Unknown";
  const words = status.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export default function Dashboard() {
  const navigate = useNavigate();
  const { role, isDeparting } = useRole();
  const canCreateQuiz = canAuthorQuizzes(role);
  const showAdmin = canAccessAdmin(role, isDeparting);
  const [email, setEmail] = useState("");
  const [handovers, setHandovers] = useState(null);
  const [handoverError, setHandoverError] = useState("");
  // The saved quizzes to show (null while loading), and a message if some couldn't load.
  const [quizzes, setQuizzes] = useState(null);
  const [quizError, setQuizError] = useState("");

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
        if (!controller.signal.aborted) {
          setHandoverError("Couldn’t load your handovers.");
          setQuizError("Couldn’t load your quizzes.");
        }
        return;
      }

      // Ask for the quizzes on every handover at the same time.
      // allSettled means one handover failing doesn't hide the others.
      const results = await Promise.allSettled(
        projects.map((project) => listQuizzes(project.id, { signal: controller.signal }))
      );
      if (controller.signal.aborted) return;

      const found = [];
      let anyFailed = false;
      results.forEach((result, index) => {
        if (result.status !== "fulfilled") {
          // 404 means this person can't see quizzes on this handover.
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
      <HandoverNavbar showAdmin={showAdmin} email={email} onSignOut={handleSignOut} />

      <main className="dash-main admin-main">
        <h1>Dashboard</h1>
        <p className="dash-sub">Welcome back{email ? `, ${email}` : ""}.</p>

        <section className="dash-section" aria-labelledby="current-quizzes-title">
          <div className="dash-section-head">
            <h2 id="current-quizzes-title" className="dash-section-title">Quizzes</h2>
            {canCreateQuiz
              ? <Link to="/create-quiz" className="dash-section-link">Create a quiz</Link>
              : <Link to="/take-quiz" className="dash-section-link">Take a quiz</Link>}
          </div>
          {canCreateQuiz && (
            <>
              {quizError && (
                <div className="dash-card dash-empty" role="status"><p>{quizError}</p></div>
              )}
              {!quizError && quizzes === null && (
                <div className="dash-card dash-empty"><p>Loading your quizzes…</p></div>
              )}
              {!quizError && quizzes?.length === 0 && (
                <div className="dash-card dash-empty">
                  <p>No quizzes yet. Create one from your uploaded material.</p>
                </div>
              )}
              {quizzes?.length > 0 && (
                <div className="dash-grid">
                  {quizzes.map((quiz) => (
                    <Link key={quiz.id} to="/create-quiz" className="dash-card dash-card-link">
                      <h2>{quiz.title || "Untitled quiz"}</h2>
                      <p>
                        {quiz.project_name}
                        {quiz.question_count != null && ` · ${quiz.question_count} ${quiz.question_count === 1 ? "question" : "questions"}`}                      </p>
                      <span className="dash-tag">{readableStatus(quiz.status)}</span>
                    </Link>
                  ))}
                </div>
              )}
            </>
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