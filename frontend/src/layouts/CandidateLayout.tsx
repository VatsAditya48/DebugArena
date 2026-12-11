import { useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { getAuthUser, logout } from "../services/auth";
import "../styles/CandidatePortal.css";

export default function CandidateLayout() {
  const navigate = useNavigate();
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const user = getAuthUser();
  const displayName = user?.full_name || user?.email || "Candidate";
  const initial = displayName.charAt(0).toUpperCase();

  const handleLogout = async () => {
    setIsLoggingOut(true);
    try {
      await logout();
    } catch {
      // Clear local session regardless of network outcome.
    } finally {
      navigate("/login", { replace: true });
      setIsLoggingOut(false);
    }
  };

  return (
    <div className="candidate-shell">
      <aside className="candidate-sidebar">
        <div className="candidate-brand">Debug<span>Arena</span></div>
        <p className="candidate-menu-label">CANDIDATE PORTAL</p>
        <nav className="candidate-nav">
          <NavLink to="/candidate">⌂ <span>Workspace</span></NavLink>
        </nav>
        <button
          type="button"
          className="candidate-logout"
          onClick={handleLogout}
          disabled={isLoggingOut}
        >
          ↪ <span>{isLoggingOut ? "Logging out..." : "Log out"}</span>
        </button>
      </aside>
      <main className="candidate-main">
        <header className="candidate-topbar">
          <div><span className="candidate-eyebrow">TECHNICAL ASSESSMENT PLATFORM</span><h1>Candidate Workspace</h1></div>
          <div className="candidate-user"><span className="candidate-avatar">{initial}</span> {displayName}</div>
        </header>
        <Outlet />
      </main>
    </div>
  );
}
