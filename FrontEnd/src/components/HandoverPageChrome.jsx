import { Link, NavLink, useLocation } from "react-router-dom";
import { canAuthorQuizzes } from "../lib/roles.js";
import { useRole } from "../lib/useRole.js";
import "../styles/dashboard.css";
import "../styles/admin.css";
import "../styles/landing.css";
import "../pages/upload.css";

export const workflowMain = "w-full mx-auto max-w-5xl px-4 py-8 sm:px-6";
export const workflowCard = "rounded-xl bg-white p-5 shadow-sm sm:p-6";
export const workflowPrimary = "inline-flex items-center justify-center gap-2 rounded-lg border-0 bg-brand-red px-5 py-2.5 text-sm font-medium text-white no-underline transition hover:bg-brand-red-dark disabled:cursor-not-allowed disabled:bg-gray-200 disabled:text-gray-500";
export const workflowSecondary = "rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-700 no-underline enabled:hover:border-red-300 enabled:hover:bg-red-50 enabled:hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-50";

// Glow that follows the mouse over the top nav (same as the landing page).
function moveNavbarGlow(event) {
  if (event.pointerType !== "mouse") return;
  const bounds = event.currentTarget.getBoundingClientRect();
  event.currentTarget.style.setProperty("--glow-x", `${event.clientX - bounds.left}px`);
  event.currentTarget.style.setProperty("--glow-y", `${event.clientY - bounds.top}px`);
}

const navClass = ({ isActive }) => (isActive ? "is-active" : undefined);

export function HandoverNavbar({ showAdmin, email, onSignOut, signingOut = false }) {
  const { role } = useRole();
  const { pathname } = useLocation();
  const quizActive = ["/create-quiz", "/take-quiz"].includes(pathname.replace(/\/$/, ""));

  return (
    <nav className="landing-navbar" aria-label="Main" onPointerMove={moveNavbarGlow}>
      <Link className="landing-nav-brand" to="/dashboard" aria-label="Handover Helper dashboard">
        H<span>H</span>
      </Link>
      <div className="landing-nav-group landing-nav-main">
        <NavLink to="/dashboard" className={navClass}>Dashboard</NavLink>
        <NavLink to="/upload" className={navClass}>Upload Files</NavLink>
        <NavLink to="/learn" className={navClass}>Learn</NavLink>
        <Link
          to={canAuthorQuizzes(role) ? "/create-quiz" : "/take-quiz"}
          className={quizActive ? "is-active" : undefined}
          aria-current={quizActive ? "page" : undefined}
        >
          Quizzes
        </Link>
        {showAdmin && <NavLink to="/admin" className={navClass}>Admin</NavLink>}
      </div>
      <div className="landing-nav-group landing-nav-account">
        {email && <span className="app-nav-email">{email}</span>}
        <button type="button" className="landing-nav-register" onClick={onSignOut} disabled={signingOut}>
          {signingOut ? "Signing out..." : "Sign out"}
        </button>
      </div>
    </nav>
  );
}

export function HandoverHeading({ title, children }) {
  return (
    <>
      <h1 className="m-0 text-2xl font-semibold text-white sm:text-3xl">{title}</h1>
      <p className="m-0 mt-2 text-sm text-white/80 sm:text-base">{children}</p>
    </>
  );
}

const STEPS = [
  { label: "Gather", path: "/upload" },
  { label: "Learn", path: "/learn" },
  { label: "Close the gaps", path: "/close-gaps" },
];

function stepLabel(number, label, isCurrent) {
  return (
    <>
      <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] ${isCurrent ? "bg-white/20 text-white" : "bg-red-50 text-brand-red"}`}>
        {number}
      </span>
      <span className="truncate">{label}</span>
    </>
  );
}

export function StepTracker({ currentStep }) {
  return (
    <ol
      aria-label="Handover steps"
      className="m-0 grid list-none grid-cols-3 gap-2 p-0 sm:gap-3"
    >
      {STEPS.map(({ label, path }, index) => {
        const number = index + 1;
        const isCurrent = number === currentStep;

        return (
          <li
            key={label}
            aria-current={isCurrent ? "step" : undefined}
            className={`flex items-center justify-center gap-2 rounded-lg px-2 py-2 text-xs sm:justify-start sm:px-3 sm:text-sm ${
              isCurrent
                ? "bg-brand-red font-medium text-white shadow-sm"
                : "bg-white text-gray-600 shadow-sm"
            }`}
          >
            <Link className="flex w-full items-center justify-center gap-2 text-inherit no-underline sm:justify-start" to={path}>
              {stepLabel(number, label, isCurrent)}
            </Link>
          </li>
        );
      })}
    </ol>
  );
}
