import { Navigate, NavLink, useLocation } from "react-router-dom";
import { canAuthorQuizzes } from "../lib/roles.js";
import { useRole } from "../lib/useRole.js";

export function QuizRoute({ children, authoring = false }) {
  const { status, role } = useRole();
  const { search } = useLocation();

  if (status === "loading") return <p className="p-6" role="status">Checking access…</p>;
  if (status === "signed-out") return <Navigate to="/login" replace />;
  if (authoring && !canAuthorQuizzes(role)) {
    return <Navigate to={`/take-quiz${search}`} replace />;
  }
  return children;
}

export function QuizTabs({ handoverId }) {
  const { role } = useRole();
  if (!canAuthorQuizzes(role)) return null;

  const search = handoverId ? `?${new URLSearchParams({ handover: handoverId })}` : "";
  return (
    <nav className="quiz-tabs" aria-label="Quizzes">
      <NavLink to={`/create-quiz${search}`}>Create Quiz</NavLink>
      <NavLink to={`/take-quiz${search}`}>Take Quiz</NavLink>
    </nav>
  );
}
