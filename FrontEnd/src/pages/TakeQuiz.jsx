import { QuizTabs } from "../components/QuizNavigation.jsx";
import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { supabase } from "../lib/supabaseClient.js";
import { useRole } from "../lib/useRole.js";
import { canAccessAdmin, canAuthorQuizzes } from "../lib/roles.js";
import { handoverApi } from "../lib/handoverApi.js";
import {
  ApiUnavailableError,
  getQuizToTake,
  listAssessmentResults,
  listQuizAttempts,
  listQuizzes,
  submitQuizAttempt,
} from "../lib/quizApi.js";
import { HandoverNavbar, HandoverHeading, workflowMain } from "../components/HandoverPageChrome.jsx";
import "../styles/dashboard.css";
import "../styles/admin.css";
import "../styles/create-quiz.css";
import "../styles/landing.css";

function errorMessage(error, fallback) {
  if (error instanceof ApiUnavailableError) {
    return "The quiz service is not reachable. Make sure the backend is running and try again.";
  }
  return error?.detail ?? fallback;
}

export default function TakeQuiz() {
  const navigate = useNavigate();
  const { role, isDeparting } = useRole();
  const showAdmin = canAccessAdmin(role, isDeparting);
  const [searchParams, setSearchParams] = useSearchParams();
  const handoverId = searchParams.get("handover") ?? "";
  const [email, setEmail] = useState("");
  const [handovers, setHandovers] = useState([]);
  // Published quizzes for the chosen handover, or null while loading.
  const [quizzes, setQuizzes] = useState(null);
  // The quiz being taken: { id, title, questions } (no correct answers).
  const [quiz, setQuiz] = useState(null);
  const [picks, setPicks] = useState({});
  // The graded result returned by the server after submitting.
  const [result, setResult] = useState(null);
  const [attempts, setAttempts] = useState([]);
  const [assessment, setAssessment] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(null);

  useEffect(() => {
    supabase.auth.getUser().then(({ data }) => setEmail(data.user?.email ?? ""));
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    handoverApi("/handovers", { signal: controller.signal })
      .then((rows) => {
        if (!controller.signal.aborted) setHandovers(Array.isArray(rows) ? rows : []);
      })
      .catch(() => {
        if (!controller.signal.aborted) setHandovers([]);
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!handoverId) return undefined;
    let active = true;
    listQuizzes(handoverId)
      .then((rows) => {
        if (!active) return;
        setQuizzes(rows.filter((item) => item.status === "published"));
      })
      .catch((error) => {
        if (!active) return;
        setQuizzes([]);
        setMessage(errorMessage(error, "Quizzes for this handover could not be loaded."));
      });
    return () => {
      active = false;
    };
  }, [handoverId]);

  async function handleSignOut() {
    await supabase.auth.signOut();
    navigate("/");
  }

  function selectHandover(nextId) {
    setSearchParams(nextId ? { handover: nextId } : {}, { replace: true });
    setQuizzes(null);
    setQuiz(null);
    setResult(null);
    setAssessment(null);
    setMessage("");
  }

  async function reviewResults(item) {
    setBusy(item.id);
    setAssessment(null);
    setMessage("");
    try {
      const rows = await listAssessmentResults(item.id);
      setAssessment({ title: item.title, rows });
    } catch (error) {
      setMessage(errorMessage(error, "Assessment results could not be loaded."));
    } finally {
      setBusy(null);
    }
  }

  async function startQuiz(quizId) {
    setBusy(quizId);
    setMessage("");
    try {
      const [loaded, past] = await Promise.all([
        getQuizToTake(quizId),
        listQuizAttempts(quizId).catch(() => []),
      ]);
      setQuiz(loaded);
      setAttempts(past);
      setPicks({});
      setResult(null);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (error) {
      setMessage(errorMessage(error, "This quiz could not be opened."));
    } finally {
      setBusy(null);
    }
  }

  async function submit() {
    setBusy("submit");
    setMessage("Checking your answers…");
    try {
      const graded = await submitQuizAttempt(
        quiz.id,
        Object.entries(picks).map(([questionId, selectedIndex]) => ({
          question_id: questionId,
          selected_index: selectedIndex,
        })),
      );
      setResult(graded);
      setMessage("");
      setAttempts((previous) => [{ ...graded, id: graded.attempt_id }, ...previous]);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (error) {
      setMessage(errorMessage(error, "Your answers could not be submitted. Please try again."));
    } finally {
      setBusy(null);
    }
  }

  function backToList() {
    setQuiz(null);
    setResult(null);
    setPicks({});
    setMessage("");
  }

  const resultById = result
    ? Object.fromEntries(result.results.map((item) => [item.question_id, item]))
    : {};
  const allAnswered = quiz ? Object.keys(picks).length === quiz.questions.length : false;
  const canReview = canAuthorQuizzes(role) && handovers.some(
    (handover) => handover.id === handoverId && handover.can_write,
  );

  return (
    <div className="dash-shell admin-shell cq-shell quiz-page">
      <HandoverNavbar showAdmin={showAdmin} email={email} onSignOut={handleSignOut} />

      <main className={`cq-main quiz-main ${workflowMain}`}>
        <HandoverHeading title={quiz ? quiz.title : "Take a quiz"}>
          {quiz
            ? "Pick one answer for every question, then submit to see your score."
            : "Choose a handover and a published quiz to test your knowledge."}
        </HandoverHeading>
        <QuizTabs handoverId={handoverId} />
        <div className="cq-status" role="status" aria-live="polite">
          {message}
        </div>

        {!quiz && (
          <div className="cq-preview">
            <section className="dash-card cq-card">
              <div className="cq-section-head">
                <h2>Choose a quiz</h2>
              </div>
              <label htmlFor="take-handover">Handover</label>
              <select
                id="take-handover"
                value={handoverId}
                disabled={Boolean(busy)}
                onChange={(event) => selectHandover(event.target.value)}
              >
                <option value="">Select a handover</option>
                {handovers.map((handover) => (
                  <option key={handover.id} value={handover.id}>
                    {handover.project_name}
                  </option>
                ))}
              </select>
              {handoverId && quizzes === null && <small>Loading quizzes…</small>}
              {handoverId && quizzes?.length === 0 && (
                <small>No published quizzes in this handover yet.</small>
              )}
            </section>

            {quizzes?.map((item) => (
              <section className="dash-card cq-card" key={item.id}>
                <div className="cq-section-head">
                  <div>
                    <h3>{item.title}</h3>
                    <small>{item.question_count} questions</small>
                  </div>
                  <div className="quiz-row-actions">
                    {canReview && (
                      <button type="button" disabled={Boolean(busy)} onClick={() => reviewResults(item)}>
                        Review results
                      </button>
                    )}
                    <button
                      type="button"
                      className="cq-primary"
                      disabled={Boolean(busy)}
                      aria-busy={busy === item.id}
                      onClick={() => startQuiz(item.id)}
                    >
                      {busy === item.id ? "Loading…" : "Start quiz →"}
                    </button>
                  </div>
                </div>
              </section>
            ))}
            {canReview && assessment && (
              <section className="dash-card cq-card">
                <h2>{assessment.title} results</h2>
                {assessment.rows.length === 0 ? (
                  <p>No attempts submitted yet.</p>
                ) : (
                  <>
                    <p>Showing the 50 most recent attempts.</p>
                    <ul className="quiz-result-list">
                      {assessment.rows.map((attempt) => (
                        <li key={attempt.id}>
                          <strong>{attempt.participant}</strong>
                          <span>{attempt.score} / {attempt.total} ({attempt.percent}%)</span>
                          <time dateTime={attempt.completed_at}>
                            {new Date(attempt.completed_at).toLocaleString()}
                          </time>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </section>
            )}
          </div>
        )}

        {quiz && (
          <div className="cq-preview">
            <div className="dash-card cq-section-head cq-preview-head">
              <h2>{quiz.title}</h2>
              <button type="button" disabled={busy === "submit"} onClick={backToList}>
                Back to quizzes
              </button>
            </div>

            {result && (
              <div className="cq-result" role="status">
                <strong>
                  You scored {result.score} / {result.total} ({result.percent}%).
                </strong>
                <span>Review the missed questions below to guide your handover questions.</span>
                <button type="button" onClick={() => startQuiz(quiz.id)}>
                  Try again
                </button>
              </div>
            )}

            {quiz.questions.map((question, index) => {
              const graded = resultById[question.id];
              return (
                <section className="dash-card cq-card" key={question.id}>
                  <h3>{index + 1}. {question.prompt}</h3>
                  <fieldset>
                    <legend className="cq-sr-only">Answer for question {index + 1}</legend>
                    {question.options.map((option, optionIndex) => (
                      <label className="cq-answer" key={optionIndex}>
                        <input
                          type="radio"
                          name={`answer-${question.id}`}
                          checked={picks[question.id] === optionIndex}
                          disabled={Boolean(result) || busy === "submit"}
                          onChange={() =>
                            setPicks((current) => ({ ...current, [question.id]: optionIndex }))
                          }
                        />
                        {option}
                      </label>
                    ))}
                  </fieldset>
                  {graded && (
                    <p className="cq-feedback">
                      {graded.is_correct
                        ? "Correct. "
                       : `Not quite. Correct answer: ${question.options[graded.correct_index]} `}
                      {graded.explanation}
                    </p>
                  )}
                </section>
              );
            })}

            {!result && (
              <button
                type="button"
                className="cq-primary"
                disabled={!allAnswered || busy === "submit"}
                aria-busy={busy === "submit"}
                onClick={submit}
              >
                {busy === "submit" ? "Submitting…" : "Submit answers"}
              </button>
            )}

            {attempts.length > 0 && (
              <section className="dash-card cq-card">
                <h3>Your previous attempts</h3>
                {attempts.map((attempt) => (
                  <p key={attempt.id}>
                    {new Date(attempt.completed_at).toLocaleString()} · {attempt.score} /{" "}
                    {attempt.total} ({attempt.percent}%)
                  </p>
                ))}
              </section>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
