
import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import "../App.css";
import { login } from "../services/auth";

interface LoginLocationState {
  registeredEmail?: string;
  notice?: string;
}

function Login() {
  const navigate = useNavigate();
  const location = useLocation();
  const state = (location.state as LoginLocationState | null) || null;

  const [email, setEmail] = useState(state?.registeredEmail || "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError("");
    setLoading(true);

    try {
      const user = await login(email.trim(), password);
      navigate(user.role === "candidate" ? "/candidate" : "/", {
        replace: true,
      });
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to sign in. Please try again."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="auth-brand">
          Debug<span>Arena</span>
        </div>

        <p className="eyebrow">TECHNICAL ASSESSMENT PORTAL</p>
        <h1>Welcome back</h1>
        <p className="auth-description">
          Sign in with your recruiter or candidate account to continue.
        </p>

        {state?.notice && (
          <p
            role="status"
            style={{ color: "#8ce0b5", fontSize: "13px", marginBottom: "14px" }}
          >
            {state.notice}
          </p>
        )}

        <form onSubmit={handleSubmit} className="auth-form">
          <div className="form-group">
            <label htmlFor="login-email">Email Address</label>
            <input
              id="login-email"
              type="email"
              placeholder="you@company.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="username"
              required
            />
          </div>

          <div className="form-group">
            <label htmlFor="login-password">Password</label>
            <input
              id="login-password"
              type="password"
              placeholder="Enter your password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </div>

          {error && (
            <p className="auth-error" role="alert">
              {error}
            </p>
          )}

          <button
            type="submit"
            className="auth-submit"
            disabled={loading}
          >
            {loading ? "Signing in..." : "Sign In"}
          </button>
        </form>

        <p className="auth-footer">
          Candidate without an account?{" "}
          <Link to="/register" style={{ color: "#a78bfa", textDecoration: "none" }}>
            Register here
          </Link>
        </p>

        <p className="auth-note">
          Recruiter accounts are provisioned by your organization administrator.
        </p>
      </div>
    </div>
  );
}

export default Login;
