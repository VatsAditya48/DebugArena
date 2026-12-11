
import { useState } from "react";
import type { FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import Input from "../components/Input";
import Button from "../components/Button";
import { type AssessmentCreate, type AssessmentMode } from "../services/api";
import { createAssessment } from "../services/assessments";
import "../App.css";

function CreateAssessment() {
  const navigate = useNavigate();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [language, setLanguage] = useState("Python");
  const [difficulty, setDifficulty] = useState<"easy" | "medium" | "hard">("easy");
  const [mode, setMode] = useState<AssessmentMode>("standard");
  const [duration, setDuration] = useState("30");
  const [questions, setQuestions] = useState("1");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError("");
    setLoading(true);

    const payload: AssessmentCreate = {
      title: title.trim(),
      description: description.trim() || null,
      language,
      difficulty,
      duration_minutes: Number(duration),
      question_count: Number(questions),
      mode,
    };

    try {
      const created = await createAssessment(payload);
      navigate(`/assessments/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Assessment creation failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <header className="topbar">
        <div>
          <p className="breadcrumb">Workspace / Assessments / Create</p>
          <h2>Create Assessment</h2>
        </div>
      </header>
      <section className="panel create-form">
        <div className="create-form-heading">
          <h3>Assessment Details</h3>
          <p>
            Configure a draft technical assessment using Docker-verified runtimes
            (Python or JavaScript). Add challenges and test cases next before publishing.
          </p>
        </div>
        <form onSubmit={handleSubmit}>
          <div className="create-form-grid">
            <Input
              label="Assessment Title"
              type="text"
              placeholder="e.g. Python Debugging Challenge"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
            />
            <div className="form-group">
              <label htmlFor="assessment-mode">Assessment Mode</label>
              <select
                id="assessment-mode"
                value={mode}
                onChange={(e) => setMode(e.target.value as AssessmentMode)}
              >
                <option value="standard">Standard (No AI Coach)</option>
                <option value="guided_debugging">Guided AI Debugging (Gemini Coach)</option>
              </select>
            </div>
            <div className="form-group">
              <label htmlFor="language">Runtime Language (Docker Sandbox)</label>
              <select
                id="language"
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
              >
                <option value="Python">Python (3.12)</option>
                <option value="JavaScript">JavaScript (Node.js 20)</option>
              </select>
            </div>
            <div className="form-group">
              <label htmlFor="difficulty">Difficulty Level</label>
              <select
                id="difficulty"
                value={difficulty}
                onChange={(e) => setDifficulty(e.target.value as typeof difficulty)}
              >
                <option value="easy">Easy</option>
                <option value="medium">Medium</option>
                <option value="hard">Hard</option>
              </select>
            </div>
            <Input
              label="Duration (minutes)"
              type="number"
              min="5"
              value={duration}
              onChange={(e) => setDuration(e.target.value)}
              required
            />
            <Input
              label="Target Question Count"
              type="number"
              min="1"
              value={questions}
              onChange={(e) => setQuestions(e.target.value)}
              required
            />
          </div>

          <div className="form-group" style={{ marginTop: "22px" }}>
            <label htmlFor="assessment-description">Description / Instructions</label>
            <textarea
              id="assessment-description"
              rows={3}
              placeholder="Optional overview and candidate instructions..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              style={{
                width: "100%",
                padding: "12px 14px",
                borderRadius: "8px",
                border: "1px solid #303647",
                background: "#0f1420",
                color: "#ffffff",
                fontFamily: "inherit",
                fontSize: "14px",
                resize: "vertical",
              }}
            />
          </div>

          {error && (
            <p className="auth-error" role="alert" style={{ marginTop: "14px" }}>
              {error}
            </p>
          )}
          <div className="form-actions">
            <Button
              type="button"
              variant="secondary"
              className="cancel-btn"
              disabled={loading}
              onClick={() => navigate("/assessments")}
            >
              Cancel
            </Button>
            <Button type="submit" variant="primary" isLoading={loading}>
              + Create Assessment & Add Challenges
            </Button>
          </div>
        </form>
      </section>
    </>
  );
}

export default CreateAssessment;
