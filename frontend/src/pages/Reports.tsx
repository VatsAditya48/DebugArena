import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import Button from "../components/Button";
import { type Assessment } from "../services/api";
import {
  listAssessmentAttempts,
  listAssessments,
  type RecruiterAttemptSummary,
} from "../services/assessments";
import "../App.css";

interface AssessmentReportRow {
  assessment: Assessment;
  totalAttempts: number;
  submittedCount: number;
  incompleteCount: number;
  avgScorePct: number | null;
}

function escapeCsvCell(value: string | number): string {
  const str = String(value);
  if (str.includes(",") || str.includes('"') || str.includes("\n")) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

function Reports() {
  const navigate = useNavigate();

  const [rows, setRows] = useState<AssessmentReportRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;

    listAssessments()
      .then(async (assessments) => {
        const computed = await Promise.all(
          assessments.map(async (assessment) => {
            const attempts: RecruiterAttemptSummary[] = await listAssessmentAttempts(
              assessment.id
            );
            const submitted = attempts.filter((a) => a.status === "submitted");
            const incomplete = attempts.filter((a) => a.status !== "submitted");
            const scorable = submitted.filter((a) => a.total_points > 0);
            const avgScorePct =
              scorable.length > 0
                ? Math.round(
                    scorable.reduce(
                      (acc, a) => acc + (a.score / a.total_points) * 100,
                      0
                    ) / scorable.length
                  )
                : null;

            return {
              assessment,
              totalAttempts: attempts.length,
              submittedCount: submitted.length,
              incompleteCount: incomplete.length,
              avgScorePct,
            };
          })
        );

        if (!active) return;
        setRows(computed);
        setError("");
      })
      .catch((err) => {
        if (!active) return;
        setError(
          err instanceof Error ? err.message : "Failed to compute assessment reports."
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const totalAttempts = rows.reduce((sum, r) => sum + r.totalAttempts, 0);
  const totalSubmitted = rows.reduce((sum, r) => sum + r.submittedCount, 0);
  const scoredRows = rows.filter((r) => r.avgScorePct !== null);
  const overallAvgPct =
    scoredRows.length > 0
      ? Math.round(
          scoredRows.reduce((sum, r) => sum + (r.avgScorePct ?? 0), 0) /
            scoredRows.length
        )
      : null;

  const downloadReport = () => {
    const headers = [
      "Assessment",
      "Status",
      "Mode",
      "Language",
      "Total Attempts",
      "Submitted",
      "Incomplete",
      "Avg Score (%)",
    ];
    const csvLines = [
      headers.map(escapeCsvCell).join(","),
      ...rows.map((r) =>
        [
          r.assessment.title,
          r.assessment.status,
          r.assessment.mode,
          r.assessment.language,
          r.totalAttempts,
          r.submittedCount,
          r.incompleteCount,
          r.avgScorePct !== null ? `${r.avgScorePct}%` : "N/A",
        ]
          .map(escapeCsvCell)
          .join(",")
      ),
    ];

    const blob = new Blob([csvLines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.setAttribute("download", "DebugArena_Performance_Report.csv");
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
  };

  return (
    <>
      <header className="topbar">
        <div>
          <h2>Reports & Analytics</h2>
          <p>
            Aggregated assessment performance computed from live attempt records
          </p>
        </div>

        <Button
          onClick={downloadReport}
          disabled={loading || rows.length === 0}
        >
          Export CSV Report
        </Button>
      </header>

      {error && (
        <p style={{ color: "#f87171", marginBottom: "14px" }} role="alert">
          {error}
        </p>
      )}

      <section className="stats">
        <div className="stat-card">
          <p>Assessments</p>
          <h2>{loading ? "…" : rows.length}</h2>
          <span>Organization total</span>
        </div>
        <div className="stat-card">
          <p>Total Attempts</p>
          <h2>{loading ? "…" : totalAttempts}</h2>
          <span>Across all assessments</span>
        </div>
        <div className="stat-card">
          <p>Completed Attempts</p>
          <h2>{loading ? "…" : totalSubmitted}</h2>
          <span>Submitted status</span>
        </div>
        <div className="stat-card">
          <p>Mean Submitted Score</p>
          <h2>
            {loading ? "…" : overallAvgPct !== null ? `${overallAvgPct}%` : "—"}
          </h2>
          <span>Average percentage</span>
        </div>
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h3>Assessment Breakdown</h3>
          <span>{rows.length} assessments</span>
        </div>

        {loading ? (
          <p style={{ color: "#9da6bb" }}>Computing report metrics...</p>
        ) : rows.length === 0 ? (
          <p style={{ color: "#9da6bb" }}>No assessments available to report.</p>
        ) : (
          <table className="sub-table">
            <thead>
              <tr>
                <th>Assessment</th>
                <th>Mode / Language</th>
                <th>Status</th>
                <th>Attempts</th>
                <th>Submitted</th>
                <th>Incomplete</th>
                <th>Avg Score</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.assessment.id}>
                  <td>{r.assessment.title}</td>
                  <td>
                    {r.assessment.mode === "guided_debugging"
                      ? "Guided AI"
                      : "Standard"}{" "}
                    · {r.assessment.language}
                  </td>
                  <td>
                    <span
                      className={`status ${
                        r.assessment.status === "published"
                          ? "active-status"
                          : "draft"
                      }`}
                    >
                      {r.assessment.status}
                    </span>
                  </td>
                  <td>{r.totalAttempts}</td>
                  <td>{r.submittedCount}</td>
                  <td>{r.incompleteCount}</td>
                  <td>{r.avgScorePct !== null ? `${r.avgScorePct}%` : "—"}</td>
                  <td>
                    <button
                      type="button"
                      className="sub-action-btn"
                      onClick={() => navigate(`/assessments/${r.assessment.id}`)}
                    >
                      Open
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

export default Reports;
