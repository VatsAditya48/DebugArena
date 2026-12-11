import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import Button from "../components/Button";
import { type Assessment } from "../services/api";
import {
  listAssessmentAttempts,
  listAssessments,
  type RecruiterAttemptSummary,
} from "../services/assessments";
import { getAuthUser } from "../services/auth";
import "../App.css";

interface DashboardData {
  assessments: Assessment[];
  attemptsByAssessment: Record<string, RecruiterAttemptSummary[]>;
}

function Dashboard() {
  const navigate = useNavigate();
  const user = getAuthUser();
  const displayName = user?.full_name || "Recruiter";
  const initial = displayName.charAt(0).toUpperCase();

  const [data, setData] = useState<DashboardData>({
    assessments: [],
    attemptsByAssessment: {},
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;

    listAssessments()
      .then(async (assessments) => {
        const attemptEntries = await Promise.all(
          assessments.map(async (assessment) => {
            const attempts = await listAssessmentAttempts(assessment.id);
            return [assessment.id, attempts] as const;
          })
        );
        if (!active) return;
        const map: Record<string, RecruiterAttemptSummary[]> = {};
        for (const [id, attempts] of attemptEntries) {
          map[id] = attempts;
        }
        setData({ assessments, attemptsByAssessment: map });
        setError("");
      })
      .catch((err) => {
        if (!active) return;
        setError(
          err instanceof Error ? err.message : "Failed to load recruiter overview."
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const allAttempts = Object.values(data.attemptsByAssessment).flat();
  const uniqueCandidateIds = new Set(allAttempts.map((a) => a.candidate_id));
  const publishedCount = data.assessments.filter(
    (a) => a.status === "published"
  ).length;
  const guidedCount = data.assessments.filter(
    (a) => a.mode === "guided_debugging"
  ).length;
  const submittedAttemptsCount = allAttempts.filter(
    (a) => a.status === "submitted"
  ).length;
  const inProgressAttemptsCount = allAttempts.filter(
    (a) => a.status === "in_progress"
  ).length;

  const recentAssessments = [...data.assessments]
    .sort(
      (a, b) =>
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
    )
    .slice(0, 6);

  return (
    <>
      <header className="topbar">
        <div>
          <h2>Welcome back, {displayName}</h2>
          <p>
            Overview of assessments, live candidate attempts, and Guided AI mode
          </p>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
          <Button onClick={() => navigate("/create-assessment")}>
            + Create Assessment
          </Button>
          <div className="user">
            <div className="avatar">{initial}</div>
            <span>{displayName}</span>
          </div>
        </div>
      </header>

      {error && (
        <p style={{ color: "#f87171", marginBottom: "16px" }} role="alert">
          {error}
        </p>
      )}

      <section className="stats">
        <div className="stat-card">
          <p>Total Assessments</p>
          <h2>{loading ? "…" : data.assessments.length}</h2>
          <span>
            {publishedCount} published · {guidedCount} Guided AI
          </span>
        </div>
        <div className="stat-card">
          <p>Attempting Candidates</p>
          <h2>{loading ? "…" : uniqueCandidateIds.size}</h2>
          <span>{allAttempts.length} total attempts</span>
        </div>
        <div className="stat-card">
          <p>Completed Submissions</p>
          <h2>{loading ? "…" : submittedAttemptsCount}</h2>
          <span>Finalized attempts</span>
        </div>
        <div className="stat-card">
          <p>In-Progress Attempts</p>
          <h2>{loading ? "…" : inProgressAttemptsCount}</h2>
          <span>Active sessions</span>
        </div>
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h3>Recent Assessments</h3>
          <button
            type="button"
            className="sub-action-btn"
            onClick={() => navigate("/assessments")}
          >
            View All Assessments
          </button>
        </div>

        {loading ? (
          <p style={{ color: "#9da6bb" }}>Loading assessments...</p>
        ) : recentAssessments.length === 0 ? (
          <div style={{ color: "#9da6bb" }}>
            <p style={{ marginBottom: "12px" }}>
              No assessments created yet for your organization.
            </p>
            <Button onClick={() => navigate("/create-assessment")}>
              Create Your First Assessment
            </Button>
          </div>
        ) : (
          recentAssessments.map((item) => {
            const attemptList = data.attemptsByAssessment[item.id] ?? [];
            return (
              <div className="assessment" key={item.id}>
                <div>
                  <h4>{item.title}</h4>
                  <p>
                    {item.language} · {item.difficulty} · {item.duration_minutes}{" "}
                    mins ·{" "}
                    {item.mode === "guided_debugging"
                      ? "Guided AI Debugging"
                      : "Standard"}{" "}
                    · {attemptList.length} attempts
                  </p>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                  <span
                    className={`status ${
                      item.status === "published" ? "active-status" : "draft"
                    }`}
                  >
                    {item.status}
                  </span>
                  <Button
                    variant="secondary"
                    style={{ padding: "8px 14px", fontSize: "13px" }}
                    onClick={() => navigate(`/assessments/${item.id}`)}
                  >
                    Manage
                  </Button>
                </div>
              </div>
            );
          })
        )}
      </section>
    </>
  );
}

export default Dashboard;
