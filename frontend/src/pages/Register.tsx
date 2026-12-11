
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import Input from "../components/Input";
import Button from "../components/Button";
import { registerCandidate } from "../services/auth";
import "../App.css";

function Register() {
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError("");

    const trimmedName = name.trim();
    const trimmedEmail = email.trim();

    if (trimmedName.length < 2) {
      setError("Full name must contain at least 2 characters.");
      return;
    }

    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    if (password.length < 8) {
      setError("Password must contain at least 8 characters.");
      return;
    }

    if (new TextEncoder().encode(password).length > 72) {
      setError("Password must not exceed 72 UTF-8 bytes.");
      return;
    }

    setLoading(true);
    try {
      const created = await registerCandidate(trimmedName, trimmedEmail, password);
      navigate("/login", {
        replace: true,
        state: {
          registeredEmail: created.email,
          notice: "Candidate account created. Please sign in to continue.",
        },
      });
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to create account. Please try again."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      className="auth-page"
      style={{
        minHeight: "100vh",
        display: "flex",
        justifyContent: "center",
        alignItems: "center",
        padding: "32px 16px",
      }}
    >
      <div
        className="auth-card"
        style={{
          width: "100%",
          maxWidth: "480px",
          padding: "36px",
        }}
      >
        <div style={{ textAlign: "center", marginBottom: "28px" }}>
          <h1 style={{ fontSize: "30px", marginBottom: "8px" }}>
            Debug<span style={{ color: "#8b5cf6" }}>Arena</span>
          </h1>

          <h2 style={{ fontSize: "23px", marginBottom: "8px" }}>
            Create your candidate account
          </h2>

          <p style={{ color: "#929bb1", fontSize: "14px" }}>
            Sign up to access published technical assessments on DebugArena.
          </p>
        </div>

        <form onSubmit={handleSubmit}>
          <div style={{ display: "grid", gap: "18px" }}>
            <Input
              label="Full Name"
              placeholder="Enter your full name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              minLength={2}
              required
            />

            <Input
              label="Email Address"
              type="email"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="email"
              required
            />

            <Input
              label="Password"
              type="password"
              placeholder="Create a password (min 8 chars)"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              minLength={8}
              autoComplete="new-password"
              required
            />

            <Input
              label="Confirm Password"
              type="password"
              placeholder="Re-enter your password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              minLength={8}
              autoComplete="new-password"
              required
            />

            {error && (
              <p role="alert" style={{ color: "#f87171", fontSize: "13px" }}>
                {error}
              </p>
            )}

            <Button type="submit" className="auth-submit" isLoading={loading}>
              Create Candidate Account
            </Button>
          </div>
        </form>

        <p
          style={{
            textAlign: "center",
            marginTop: "24px",
            fontSize: "14px",
            color: "#929bb1",
          }}
        >
          Already have an account?{" "}
          <Link
            to="/login"
            style={{ color: "#a78bfa", textDecoration: "none" }}
          >
            Sign in
          </Link>
        </p>

        <p className="auth-note">
          AI-Powered Technical Assessment Platform
        </p>
      </div>
    </div>
  );
}

export default Register;
