
import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Navigate, Routes, Route } from "react-router-dom";

import App from "./App.jsx";
import Login from "./pages/login.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Admin from "./pages/Admin.jsx";
import Upload from "./pages/upload.jsx";
import Learn from "./pages/Learn.jsx";
import CreateQuiz from "./pages/CreateQuiz.jsx";
import TakeQuiz from "./pages/TakeQuiz.jsx";
import CloseGaps from "./pages/CloseGaps.jsx";
import HandoverWorkflow from "./pages/HandoverWorkflow.jsx";
import RequireAdmin from "./components/RequireAdmin.jsx";
import { QuizRoute } from "./components/QuizNavigation.jsx";
import { RoleProvider } from "./lib/useRole.js";

import "./index.css";
import "./styles/login.css";

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <RoleProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<App />} />

          <Route path="/login" element={<Login />} />

          <Route path="/dashboard" element={<Dashboard />} />

          <Route
            path="/handovers/:handoverId"
            element={<HandoverWorkflow />}
          />

          <Route
            path="/handover-workflow"
            element={<Navigate to="/dashboard" replace />}
          />

          <Route
            path="/admin"
            element={
              <RequireAdmin>
                <Admin />
              </RequireAdmin>
            }
          />

          <Route path="/upload" element={<Upload />} />

          <Route path="/learn" element={<Learn />} />

          <Route path="/create-quiz" element={<QuizRoute authoring><CreateQuiz /></QuizRoute>} />
          <Route path="/take-quiz" element={<QuizRoute><TakeQuiz /></QuizRoute>} />
          <Route path="/close-gaps" element={<CloseGaps />} />
        </Routes>
      </BrowserRouter>
    </RoleProvider>
  </React.StrictMode>
);
