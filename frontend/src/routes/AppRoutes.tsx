
import { useEffect, useState } from "react";
import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
  Outlet,
} from "react-router-dom";

import { AUTH_INVALIDATED_EVENT } from "../services/api";
import {
  getCurrentUser,
  clearAuthUser,
  type AuthUser,
} from "../services/auth";

import Dashboard from "../pages/Dashboard";
import Assessments from "../pages/Assessments";
import AssessmentDetail from "../pages/AssessmentDetail";
import AttemptReview from "../pages/AttemptReview";
import CreateAssessment from "../pages/CreateAssessment";
import Candidate from "../pages/Candidate";
import Submissions from "../pages/Submissions";
import Reports from "../pages/Reports";
import Settings from "../pages/Settings";
import HelpSupport from "../pages/HelpSupport";
import Login from "../pages/Login";
import Register from "../pages/Register";
import CandidatePortal from "../pages/CandidatePortal";

import CandidateLayout from "../layouts/CandidateLayout";
import RecruiterLayout from "../layouts/RecruiterLayout";

function ProtectedRoute({ allowedRoles }: { allowedRoles: string[] }) {
  const [checking, setChecking] = useState(true);
  const [user, setUser] = useState<AuthUser | null>(null);

  useEffect(() => {
    let active = true;

    getCurrentUser()
      .then((verifiedUser) => {
        if (active) setUser(verifiedUser);
      })
      .catch(() => {
        clearAuthUser();
        if (active) setUser(null);
      })
      .finally(() => {
        if (active) setChecking(false);
      });

    const handleInvalidated = () => {
      clearAuthUser();
      if (active) setUser(null);
    };

    window.addEventListener(AUTH_INVALIDATED_EVENT, handleInvalidated);
    return () => {
      active = false;
      window.removeEventListener(AUTH_INVALIDATED_EVENT, handleInvalidated);
    };
  }, []);

  if (checking) {
    return (
      <div className="auth-page">
        <p>Verifying your session...</p>
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  if (!allowedRoles.includes(user.role)) {
    return (
      <Navigate
        to={user.role === "candidate" ? "/candidate" : "/"}
        replace
      />
    );
  }

  return <Outlet />;
}

export default function AppRoutes() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />

        <Route element={<ProtectedRoute allowedRoles={["recruiter"]} />}>
          <Route element={<RecruiterLayout />}>
            <Route index element={<Dashboard />} />
            <Route path="assessments" element={<Assessments />} />
            <Route path="assessments/:assessmentId" element={<AssessmentDetail />} />
            <Route
              path="assessments/:assessmentId/attempts/:attemptId"
              element={<AttemptReview />}
            />
            <Route path="create-assessment" element={<CreateAssessment />} />
            <Route path="candidates" element={<Candidate />} />
            <Route path="submissions" element={<Submissions />} />
            <Route path="reports" element={<Reports />} />
            <Route path="settings" element={<Settings />} />
            <Route path="help" element={<HelpSupport />} />
          </Route>
        </Route>

        <Route element={<ProtectedRoute allowedRoles={["candidate"]} />}>
          <Route path="/candidate" element={<CandidateLayout />}>
            <Route index element={<CandidatePortal />} />
          </Route>
        </Route>

        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
