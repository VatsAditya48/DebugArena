import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { type Assessment } from "../services/api";
import {
  listAssessmentAttempts,
  listAssessments,
  type RecruiterAttemptSummary,
} from "../services/assessments";
import "../App.css";

interface CandidateParticipation {
  candidateId: string;
  candidateName: string;
  candidateEmail: string;
  attemptsCount: number;
  submittedCount: number;
  latestAssessment: Assessment;
  latestAttempt: RecruiterAttemptSummary;
  bestScorePct: number;
}

function Candidate() {
  const navigate = useNavigate();

  const [candidates, setCandidates] = useState<CandidateParticipation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("All");

  useEffect(() => {
    let active = true;

    listAssessments()
      .then(async (assessments) => {
        const grouped = new Map<
          string,
          Array<{ assessment: Assessment; attempt: RecruiterAttemptSummary }>
        >();

        const allLists = await Promise.all(
          assessments.map(async (assessment) => {
            const attempts = await listAssessmentAttempts(assessment.id);
            return attempts.map((attempt) => ({ assessment, attempt }));
          })
        );

        for (const item of allLists.flat()) {
          const existing = grouped.get(item.attempt.candidate_id) ?? [];
          existing.push(item);
          grouped.set(item.attempt.candidate_id, existing);
        }

        const aggregated: CandidateParticipation[] = [];
        for (const [candidateId, records] of grouped.entries()) {
          records.sort(
            (a, b) =>
              new Date(b.attempt.started_at).getTime() -
              new Date(a.attempt.started_at).getTime()
          );
          const latest = records[0];
          const submittedCount = records.filter(
            (r) => r.attempt.status === "submitted"
          ).length;
          const bestScorePct = records.reduce((best, r) => {
            if (r.attempt.total_points <= 0) return best;
            const pct = Math.round((r.attempt.score / r.attempt.total_points) * 100);
            return Math.max(best, pct);
          }, 0);

          aggregated.push({
            candidateId,
            candidateName: latest.attempt.candidate_name,
            candidateEmail: latest.attempt.candidate_email,
            attemptsCount: records.length,
            submittedCount,
            latestAssessment: latest.assessment,
            latestAttempt: latest.attempt,
            bestScorePct,
          });
        }

        aggregated.sort(
          (a, b) =>
            new Date(b.latestAttempt.started_at).getTime() -
            new Date(a.latestAttempt.started_at).getTime()
        );

        if (!active) return;
        setCandidates(aggregated);
        setError("");
      })
      .catch((err) => {
        if (!active) return;
        setError(
          err instanceof Error ? err.message : "Failed to load candidate participation."
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const filtered = candidates.filter((c) => {
    const query = search.trim().toLowerCase();
    const matchesSearch =
      query === "" ||
      c.candidateName.toLowerCase().includes(query) ||
      c.candidateEmail.toLowerCase().includes(query);

    const matchesStatus =
      statusFilter === "All" ||
      c.latestAttempt.status.toLowerCase() === statusFilter.toLowerCase();

    return matchesSearch && matchesStatus;
  });

  return (
    <>
      <header className="topbar">
        <div>
          <h2>Candidates</h2>
          <p>
            Candidates who have started or submitted assessments in your organization
          </p>
        </div>

        <input
          type="text"
          placeholder="Search candidate name or email..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="sub-search"
        />
      </header>

      <div
        style={{
          background: "#131722",
          border: "1px solid #262c3d",
          borderRadius: "10px",
          padding: "12px 16px",
          marginBottom: "18px",
          fontSize: "13px",
          color: "#b6bfd4",
        }}
      >
        Candidates self-register via <code>/register</code> and appear here automatically
        once they start any published assessment. (Dedicated candidate invitations and
        CRM management endpoints are not yet enabled in the backend.)
      </div>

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
          <h3>Active & Past Candidates</h3>
          <span>{filtered.length} candidates</span>
        </div>

        {loading ? (
          <p style={{ color: "#9da6bb" }}>Loading candidates...</p>
        ) : filtered.length === 0 ? (
          <p style={{ color: "#9da6bb" }}>
            No candidates match your search or filter yet.
          </p>
        ) : (
          <table className="sub-table">
            <thead>
              <tr>
                <th>Candidate</th>
                <th>Latest Assessment</th>
                <th>Attempts</th>
                <th>Best Score</th>
                <th>Latest Status</th>
                <th>Last Activity</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((c) => (
                <tr key={c.candidateId}>
                  <td>
                    <div>{c.candidateName}</div>
                    <small style={{ color: "#94a3b8" }}>{c.candidateEmail}</small>
                  </td>
                  <td>{c.latestAssessment.title}</td>
                  <td>
                    {c.attemptsCount} ({c.submittedCount} submitted)
                  </td>
                  <td>{c.bestScorePct}%</td>
                  <td>
                    <span
                      className={`status ${
                        c.latestAttempt.status === "submitted"
                          ? "active-status"
                          : c.latestAttempt.status === "in_progress"
                          ? "completed"
                          : "draft"
                      }`}
                    >
                      {c.latestAttempt.status}
                    </span>
                  </td>
                  <td>{new Date(c.latestAttempt.started_at).toLocaleString()}</td>
                  <td>
                    <button
                      type="button"
                      className="sub-action-btn"
                      onClick={() =>
                        navigate(
                          `/assessments/${c.latestAssessment.id}/attempts/${c.latestAttempt.id}`
                        )
                      }
                    >
                      Review Latest
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

export default Candidate;
