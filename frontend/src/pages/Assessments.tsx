
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import Button from "../components/Button";
import { type Assessment } from "../services/api";
import {
  deleteAssessment,
  listAssessments,
  publishAssessment,
} from "../services/assessments";
import "../App.css";

function Assessments() {
  const navigate = useNavigate();
  const [assessments, setAssessments] = useState<Assessment[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    listAssessments()
      .then((data) => {
        if (active) setAssessments(data);
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof Error ? err.message : "Unable to load assessments."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handlePublish = async (id: string) => {
    setError("");
    setBusyId(id);
    try {
      const updated = await publishAssessment(id);
      setAssessments((prev) =>
        prev.map((a) => (a.id === id ? updated : a))
      );
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to publish assessment. Ensure at least one challenge and test case exist."
      );
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (id: string, title: string) => {
    if (!window.confirm(`Delete draft assessment "${title}"?`)) {
      return;
    }
    setError("");
    setBusyId(id);
    try {
      await deleteAssessment(id);
      setAssessments((prev) => prev.filter((a) => a.id !== id));
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Unable to delete assessment."
      );
    } finally {
      setBusyId(null);
    }
  };

  const published = assessments.filter((a) => a.status === "published").length;
  const guided = assessments.filter((a) => a.mode === "guided_debugging").length;
  const drafts = assessments.filter((a) => a.status === "draft").length;

  return (
    <>
      <header className="topbar">
        <div>
          <p className="breadcrumb">Workspace / Assessments</p>
          <h2>Assessments</h2>
        </div>
        <button type="button" onClick={() => navigate("/create-assessment")}>
          + Create Assessment
        </button>
      </header>

      <section className="stats">
        <div className="stat-card">
          <p>Total Assessments</p>
          <h2>{assessments.length}</h2>
          <span>Organization catalog</span>
        </div>
        <div className="stat-card">
          <p>Published</p>
          <h2>{published}</h2>
          <span>Open to candidates</span>
        </div>
        <div className="stat-card">
          <p>Guided AI Mode</p>
          <h2>{guided}</h2>
          <span>Gemini debugging coach</span>
        </div>
        <div className="stat-card">
          <p>Drafts</p>
          <h2>{drafts}</h2>
          <span>Editable configuration</span>
        </div>
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h3>All Assessments</h3>
          <span>Manage modes, challenges, test cases & publishing</span>
        </div>
        {loading && <p>Loading assessments...</p>}
        {error && (
          <p className="auth-error" role="alert" style={{ marginBottom: "12px" }}>
            {error}
          </p>
        )}
        {!loading && assessments.length === 0 && (
          <p style={{ color: "#929bb1" }}>No assessments created yet.</p>
        )}
        {!loading &&
          assessments.map((a) => (
            <div className="assessment" key={a.id}>
              <div>
                <h4>
                  {a.title}{" "}
                  <span
                    className="status completed"
                    style={{ marginLeft: "8px", fontSize: "10px" }}
                  >
                    {a.mode === "guided_debugging" ? "Guided AI Debugging" : "Standard"}
                  </span>
                </h4>
                <p>
                  {a.language} · {a.difficulty} · {a.duration_minutes} minutes ·{" "}
                  {a.question_count} target questions
                </p>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                <span
                  className={`status ${
                    a.status === "published" ? "active-status" : "draft"
                  }`}
                >
                  {a.status}
                </span>
                <Button
                  variant="secondary"
                  style={{ padding: "8px 12px", fontSize: "12px" }}
                  onClick={() => navigate(`/assessments/${a.id}`)}
                >
                  Manage
                </Button>
                {a.status === "draft" && (
                  <>
                    <Button
                      variant="primary"
                      style={{ padding: "8px 12px", fontSize: "12px" }}
                      isLoading={busyId === a.id}
                      onClick={() => handlePublish(a.id)}
                    >
                      Publish
                    </Button>
                    <Button
                      variant="danger"
                      style={{ padding: "8px 12px", fontSize: "12px" }}
                      isLoading={busyId === a.id}
                      onClick={() => handleDelete(a.id, a.title)}
                    >
                      Delete
                    </Button>
                  </>
                )}
              </div>
            </div>
          ))}
      </section>
    </>
  );
}

export default Assessments;
