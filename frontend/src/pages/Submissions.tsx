import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { type Assessment } from "../services/api";
import {
  listAssessmentAttempts,
  listAssessments,
  type RecruiterAttemptSummary,
} from "../services/assessments";
import "../App.css";

interface AttemptRow {
  assessment: Assessment;
  attempt: RecruiterAttemptSummary;
}

function Submissions() {
  const navigate = useNavigate();

  const [rows, setRows] = useState<AttemptRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("All");

  useEffect(() => {
    let active = true;

    listAssessments()
      .then(async (assessments) => {
        const attemptGroups = await Promise.all(
          assessments.map(async (assessment) => {
            const attempts = await listAssessmentAttempts(assessment.id);
            return attempts.map((attempt) => ({ assessment, attempt }));
          })
        );
        if (!active) return;
        const flattened = attemptGroups
          .flat()
          .sort(
            (a, b) =>
              new Date(b.attempt.started_at).getTime() -
              new Date(a.attempt.started_at).getTime()
          );
        setRows(flattened);
        setError("");
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load attempts.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const filtered = rows.filter(({ assessment, attempt }) => {
    const query = search.trim().toLowerCase();
    const matchesSearch =
      query === "" ||
      attempt.candidate_name.toLowerCase().includes(query) ||
      attempt.candidate_email.toLowerCase().includes(query) ||
      assessment.title.toLowerCase().includes(query);

    const matchesStatus =
      statusFilter === "All" ||
      attempt.status.toLowerCase() === statusFilter.toLowerCase();

    return matchesSearch && matchesStatus;
  });

  return (
    <>
      <header className="topbar">
        <div>
          <h2>Submissions & Attempts</h2>
          <p>
            Review real candidate attempts, code submissions, and Guided AI transcripts
          </p>
        </div>

        <input
          type="text"
          placeholder="Search candidate, email, or assessment..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="sub-search"
        />
      </header>

      <div className="sub-filters">
        {["All", "submitted", "in_progress", "expired", "abandoned"].map(
          (status) => (
            <button
              type="button"
              key={status}
              onClick={() => setStatusFilter(status)}
              className={`filter-btn ${statusFilter === status ? "active-filter" : ""}`}
            >
              {status === "All" ? "All" : status.replace("_", " ")}
            </button>
          )
        )}
      </div>

      {error && (
        <p style={{ color: "#f87171", marginBottom: "14px" }} role="alert">
          {error}
        </p>
      )}

      <section className="panel">
        <div className="panel-heading">
          <h3>Candidate Attempts</h3>
          <span>
            Showing {filtered.length} of {rows.length} attempts
          </span>
        </div>

        {loading ? (
          <p style={{ color: "#94a3b8" }}>Loading candidate attempts...</p>
        ) : (
          <>
            <table className="sub-table">
              <thead>
                <tr>
                  <th>Candidate</th>
                  <th>Assessment</th>
                  <th>Mode / Language</th>
                  <th>Status</th>
                  <th>Score</th>
                  <th>Started</th>
                  <th>Action</th>
                </tr>
              </thead>

              <tbody>
                {filtered.map(({ assessment, attempt }) => {
                  const pct =
                    attempt.total_points > 0
                      ? Math.round((attempt.score / attempt.total_points) * 100)
                      : 0;
                  return (
                    <tr key={attempt.id}>
                      <td>
                        <div>{attempt.candidate_name}</div>
                        <small style={{ color: "#94a3b8" }}>
                          {attempt.candidate_email}
                        </small>
                      </td>
                      <td>{assessment.title}</td>
                      <td>
                        {assessment.mode === "guided_debugging"
                          ? "Guided AI"
                          : "Standard"}{" "}
                        · {assessment.language}
                      </td>
                      <td>
                        <span
                          className={`status ${
                            attempt.status === "submitted"
                              ? "active-status"
                              : attempt.status === "in_progress"
                              ? "completed"
                              : "draft"
                          }`}
                        >
                          {attempt.status}
                        </span>
                      </td>
                      <td>
                        {attempt.score}/{attempt.total_points} ({pct}%)
                      </td>
                      <td>{new Date(attempt.started_at).toLocaleString()}</td>
                      <td>
                        <button
                          type="button"
                          className="sub-action-btn"
                          onClick={() =>
                            navigate(
                              `/assessments/${assessment.id}/attempts/${attempt.id}`
                            )
                          }
                        >
                          Inspect Attempt
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            {filtered.length === 0 && (
              <p
                style={{
                  padding: "25px",
                  textAlign: "center",
                  color: "#94a3b8",
                }}
                role="status"
              >
                No candidate attempts match the current filter.
              </p>
            )}
          </>
        )}
      </section>
    </>
  );
}

export default Submissions;
