import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import Button from "../components/Button";
import Input from "../components/Input";
import { type Assessment, type AssessmentMode } from "../services/api";
import {
  createChallenge,
  deleteAssessment,
  deleteChallenge,
  getAssessment,
  listAssessmentAttempts,
  listChallengesByAssessment,
  publishAssessment,
  updateAssessment,
  updateChallenge,
  type Challenge,
  type RecruiterAttemptSummary,
  type TestCaseCreate,
} from "../services/assessments";
import "../App.css";

function AssessmentDetail() {
  const { assessmentId } = useParams<{ assessmentId: string }>();
  const navigate = useNavigate();

  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [challenges, setChallenges] = useState<Challenge[]>([]);
  const [attempts, setAttempts] = useState<RecruiterAttemptSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Edit assessment form state
  const [editingMeta, setEditingMeta] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editLanguage, setEditLanguage] = useState("Python");
  const [editDifficulty, setEditDifficulty] = useState<"easy" | "medium" | "hard">("easy");
  const [editDuration, setEditDuration] = useState("30");
  const [editQuestionCount, setEditQuestionCount] = useState("1");
  const [editMode, setEditMode] = useState<AssessmentMode>("standard");
  const [savingMeta, setSavingMeta] = useState(false);
  const [publishing, setPublishing] = useState(false);

  // Add challenge form state
  const [showAddChallenge, setShowAddChallenge] = useState(false);
  const [chTitle, setChTitle] = useState("");
  const [chDescription, setChDescription] = useState("");
  const [chConstraints, setChConstraints] = useState("");
  const [chStarterCode, setChStarterCode] = useState("");
  const [chOrderIndex, setChOrderIndex] = useState("0");
  const [chTestCases, setChTestCases] = useState<TestCaseCreate[]>([
    { input: "", expected_output: "", is_hidden: false, points: 10 },
    { input: "", expected_output: "", is_hidden: true, points: 20 },
  ]);
  const [savingChallenge, setSavingChallenge] = useState(false);

  // Inline challenge metadata edit state
  const [editingChallengeId, setEditingChallengeId] = useState<string | null>(null);
  const [editChTitle, setEditChTitle] = useState("");
  const [editChDesc, setEditChDesc] = useState("");
  const [editChConstraints, setEditChConstraints] = useState("");
  const [editChStarter, setEditChStarter] = useState("");
  const [editChOrder, setEditChOrder] = useState("0");

  const hydrateMetaForm = (a: Assessment) => {
    setEditTitle(a.title);
    setEditDescription(a.description || "");
    setEditLanguage(
      a.language.toLowerCase().includes("javascript") ? "JavaScript" : "Python"
    );
    setEditDifficulty(a.difficulty);
    setEditDuration(String(a.duration_minutes));
    setEditQuestionCount(String(a.question_count));
    setEditMode(a.mode);
  };

  useEffect(() => {
    if (!assessmentId) return;
    let active = true;
    Promise.all([
      getAssessment(assessmentId),
      listChallengesByAssessment(assessmentId),
      listAssessmentAttempts(assessmentId),
    ])
      .then(([asmData, chData, attData]) => {
        if (!active) return;
        setAssessment(asmData);
        hydrateMetaForm(asmData);
        setChallenges(chData);
        setChOrderIndex(String(chData.length));
        setAttempts(attData);
        setError("");
      })
      .catch((err) => {
        if (active) {
          setError(
            err instanceof Error ? err.message : "Failed to load assessment."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [assessmentId]);

  const handleSaveMeta = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!assessment) return;
    setError("");
    setNotice("");
    setSavingMeta(true);
    try {
      const updated = await updateAssessment(assessment.id, {
        title: editTitle.trim(),
        description: editDescription.trim() || null,
        language: editLanguage,
        difficulty: editDifficulty,
        duration_minutes: Number(editDuration),
        question_count: Number(editQuestionCount),
        mode: editMode,
      });
      setAssessment(updated);
      hydrateMetaForm(updated);
      setEditingMeta(false);
      setNotice("Assessment updated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed.");
    } finally {
      setSavingMeta(false);
    }
  };

  const handlePublish = async () => {
    if (!assessment) return;
    setError("");
    setNotice("");
    setPublishing(true);
    try {
      const updated = await publishAssessment(assessment.id);
      setAssessment(updated);
      setEditingMeta(false);
      setShowAddChallenge(false);
      setNotice("Assessment published! Candidates can now start attempts.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Publish failed.");
    } finally {
      setPublishing(false);
    }
  };

  const handleDeleteAssessment = async () => {
    if (!assessment) return;
    if (!window.confirm(`Delete draft assessment "${assessment.title}"?`)) return;
    setError("");
    try {
      await deleteAssessment(assessment.id);
      navigate("/assessments", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed.");
    }
  };

  const handleAddTestCaseRow = () => {
    setChTestCases((prev) => [
      ...prev,
      { input: "", expected_output: "", is_hidden: true, points: 10 },
    ]);
  };

  const handleRemoveTestCaseRow = (index: number) => {
    setChTestCases((prev) => prev.filter((_, i) => i !== index));
  };

  const handleUpdateTestCaseField = <K extends keyof TestCaseCreate>(
    index: number,
    key: K,
    value: TestCaseCreate[K]
  ) => {
    setChTestCases((prev) =>
      prev.map((tc, i) => (i === index ? { ...tc, [key]: value } : tc))
    );
  };

  const handleCreateChallenge = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!assessment) return;
    setError("");
    setNotice("");

    if (chTestCases.length === 0) {
      setError("Add at least one test case before saving a challenge.");
      return;
    }

    setSavingChallenge(true);
    try {
      const created = await createChallenge({
        assessment_id: assessment.id,
        title: chTitle.trim(),
        description: chDescription.trim(),
        constraints: chConstraints.trim() || null,
        starter_code: chStarterCode.trim() ? chStarterCode : null,
        order_index: Number(chOrderIndex),
        test_cases: chTestCases.map((tc) => ({
          input: tc.input,
          expected_output: tc.expected_output,
          is_hidden: tc.is_hidden,
          points: Math.max(1, Number(tc.points) || 1),
        })),
      });
      setChallenges((prev) =>
        [...prev, created].sort((a, b) => a.order_index - b.order_index)
      );
      setChTitle("");
      setChDescription("");
      setChConstraints("");
      setChStarterCode("");
      setChOrderIndex(String(challenges.length + 1));
      setChTestCases([
        { input: "", expected_output: "", is_hidden: false, points: 10 },
        { input: "", expected_output: "", is_hidden: true, points: 20 },
      ]);
      setShowAddChallenge(false);
      setNotice(`Challenge "${created.title}" added.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add challenge.");
    } finally {
      setSavingChallenge(false);
    }
  };

  const startEditChallenge = (c: Challenge) => {
    setEditingChallengeId(c.id);
    setEditChTitle(c.title);
    setEditChDesc(c.description);
    setEditChConstraints(c.constraints || "");
    setEditChStarter(c.starter_code || "");
    setEditChOrder(String(c.order_index));
  };

  const handleSaveChallengeEdit = async (challengeId: string) => {
    setError("");
    setNotice("");
    setSavingChallenge(true);
    try {
      const updated = await updateChallenge(challengeId, {
        title: editChTitle.trim(),
        description: editChDesc.trim(),
        constraints: editChConstraints.trim() || null,
        starter_code: editChStarter.trim() ? editChStarter : null,
        order_index: Number(editChOrder),
      });
      setChallenges((prev) =>
        prev
          .map((c) => (c.id === challengeId ? updated : c))
          .sort((a, b) => a.order_index - b.order_index)
      );
      setEditingChallengeId(null);
      setNotice("Challenge updated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update challenge.");
    } finally {
      setSavingChallenge(false);
    }
  };

  const handleDeleteChallenge = async (challengeId: string, title: string) => {
    if (!window.confirm(`Delete challenge "${title}"?`)) return;
    setError("");
    setNotice("");
    try {
      await deleteChallenge(challengeId);
      setChallenges((prev) => prev.filter((c) => c.id !== challengeId));
      setNotice(`Challenge "${title}" deleted.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete challenge.");
    }
  };

  if (loading) {
    return <p>Loading assessment details...</p>;
  }

  if (!assessment) {
    return (
      <section className="panel">
        <p className="auth-error" role="alert">
          {error || "Assessment not found."}
        </p>
        <Button
          variant="secondary"
          style={{ marginTop: "12px" }}
          onClick={() => navigate("/assessments")}
        >
          Back to Assessments
        </Button>
      </section>
    );
  }

  const isDraft = assessment.status === "draft";

  return (
    <>
      <header className="topbar">
        <div>
          <p className="breadcrumb">Workspace / Assessments / {assessment.title}</p>
          <h2>{assessment.title}</h2>
        </div>
        <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
          <Button variant="secondary" onClick={() => navigate("/assessments")}>
            ← All Assessments
          </Button>
          {isDraft && (
            <>
              <Button
                variant="secondary"
                onClick={() => setEditingMeta((v) => !v)}
              >
                {editingMeta ? "Close Edit" : "Edit Details"}
              </Button>
              <Button
                variant="primary"
                isLoading={publishing}
                onClick={handlePublish}
              >
                Publish Assessment
              </Button>
              <Button variant="danger" onClick={handleDeleteAssessment}>
                Delete Draft
              </Button>
            </>
          )}
        </div>
      </header>

      {error && (
        <p className="auth-error" role="alert" style={{ marginBottom: "16px" }}>
          {error}
        </p>
      )}
      {notice && (
        <p
          role="status"
          style={{ color: "#5ce0ad", fontSize: "13px", marginBottom: "16px" }}
        >
          {notice}
        </p>
      )}

      <section className="stats">
        <div className="stat-card">
          <p>Status</p>
          <h2 style={{ fontSize: "24px", textTransform: "capitalize" }}>
            {assessment.status}
          </h2>
          <span>{isDraft ? "Editable draft" : "Live to candidates"}</span>
        </div>
        <div className="stat-card">
          <p>Assessment Mode</p>
          <h2 style={{ fontSize: "20px" }}>
            {assessment.mode === "guided_debugging"
              ? "Guided AI Debugging"
              : "Standard"}
          </h2>
          <span>{assessment.language} · {assessment.difficulty}</span>
        </div>
        <div className="stat-card">
          <p>Duration & Challenges</p>
          <h2 style={{ fontSize: "24px" }}>{assessment.duration_minutes}m</h2>
          <span>{challenges.length} configured / {assessment.question_count} target</span>
        </div>
        <div className="stat-card">
          <p>Candidate Attempts</p>
          <h2>{attempts.length}</h2>
          <span>Submitted & active sessions</span>
        </div>
      </section>

      {assessment.description && (
        <section className="panel" style={{ marginBottom: "22px" }}>
          <h4 style={{ marginBottom: "8px" }}>Description</h4>
          <p style={{ color: "#cbd5e1", fontSize: "14px", lineHeight: 1.6 }}>
            {assessment.description}
          </p>
        </section>
      )}

      {editingMeta && isDraft && (
        <section className="panel create-form" style={{ margin: "0 0 24px 0", maxWidth: "none" }}>
          <div className="create-form-heading">
            <h3>Edit Assessment Metadata</h3>
          </div>
          <form onSubmit={handleSaveMeta}>
            <div className="create-form-grid">
              <Input
                label="Title"
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
                required
              />
              <div className="form-group">
                <label htmlFor="edit-mode">Assessment Mode</label>
                <select
                  id="edit-mode"
                  value={editMode}
                  onChange={(e) => setEditMode(e.target.value as AssessmentMode)}
                >
                  <option value="standard">Standard</option>
                  <option value="guided_debugging">Guided AI Debugging</option>
                </select>
              </div>
              <div className="form-group">
                <label htmlFor="edit-language">Language</label>
                <select
                  id="edit-language"
                  value={editLanguage}
                  onChange={(e) => setEditLanguage(e.target.value)}
                >
                  <option value="Python">Python</option>
                  <option value="JavaScript">JavaScript</option>
                </select>
              </div>
              <div className="form-group">
                <label htmlFor="edit-difficulty">Difficulty</label>
                <select
                  id="edit-difficulty"
                  value={editDifficulty}
                  onChange={(e) =>
                    setEditDifficulty(e.target.value as typeof editDifficulty)
                  }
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
                value={editDuration}
                onChange={(e) => setEditDuration(e.target.value)}
                required
              />
              <Input
                label="Question Count"
                type="number"
                min="1"
                value={editQuestionCount}
                onChange={(e) => setEditQuestionCount(e.target.value)}
                required
              />
            </div>
            <div className="form-group" style={{ marginTop: "18px" }}>
              <label htmlFor="edit-desc">Description</label>
              <textarea
                id="edit-desc"
                rows={3}
                value={editDescription}
                onChange={(e) => setEditDescription(e.target.value)}
                style={{
                  width: "100%",
                  padding: "12px",
                  borderRadius: "8px",
                  border: "1px solid #303647",
                  background: "#0f1420",
                  color: "#ffffff",
                  fontSize: "14px",
                }}
              />
            </div>
            <div className="form-actions">
              <Button
                type="button"
                variant="secondary"
                className="cancel-btn"
                onClick={() => setEditingMeta(false)}
              >
                Cancel
              </Button>
              <Button type="submit" isLoading={savingMeta}>
                Save Changes
              </Button>
            </div>
          </form>
        </section>
      )}

      <section className="panel" style={{ marginBottom: "24px" }}>
        <div className="panel-heading">
          <div>
            <h3>Challenges & Test Cases</h3>
            <span style={{ color: "#929bb1", fontSize: "12px" }}>
              Hidden test cases remain strictly invisible to candidates.
            </span>
          </div>
          {isDraft && (
            <Button
              variant="primary"
              onClick={() => setShowAddChallenge((v) => !v)}
            >
              {showAddChallenge ? "Close Form" : "+ Add Challenge"}
            </Button>
          )}
        </div>

        {showAddChallenge && isDraft && (
          <form
            onSubmit={handleCreateChallenge}
            style={{
              background: "#0f1420",
              border: "1px solid #303647",
              borderRadius: "10px",
              padding: "20px",
              marginBottom: "24px",
            }}
          >
            <h4 style={{ marginBottom: "16px" }}>New Challenge</h4>
            <div className="create-form-grid">
              <Input
                label="Challenge Title"
                placeholder="e.g. Fix Binary Search Boundary"
                value={chTitle}
                onChange={(e) => setChTitle(e.target.value)}
                required
              />
              <Input
                label="Order Index"
                type="number"
                min="0"
                value={chOrderIndex}
                onChange={(e) => setChOrderIndex(e.target.value)}
                required
              />
            </div>

            <div className="da-input-group" style={{ marginTop: "16px" }}>
              <label className="da-input-label" htmlFor="ch-desc">
                Problem Description <span className="da-required">*</span>
              </label>
              <textarea
                id="ch-desc"
                rows={4}
                required
                placeholder="Describe expected behavior, input/output format, and debugging task..."
                value={chDescription}
                onChange={(e) => setChDescription(e.target.value)}
                className="da-input"
              />
            </div>

            <Input
              label="Constraints (Optional)"
              placeholder="e.g. 1 <= n <= 10^4"
              value={chConstraints}
              onChange={(e) => setChConstraints(e.target.value)}
            />

            <div className="da-input-group">
              <label className="da-input-label" htmlFor="ch-starter">
                Starter Code (Intentionally Buggy for Debugging Tasks)
              </label>
              <textarea
                id="ch-starter"
                rows={7}
                placeholder="def solve(...):"
                value={chStarterCode}
                onChange={(e) => setChStarterCode(e.target.value)}
                className="da-input"
                style={{ fontFamily: "Consolas, monospace" }}
              />
            </div>

            <div style={{ marginTop: "16px" }}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  marginBottom: "10px",
                }}
              >
                <span className="da-input-label">
                  Test Cases ({chTestCases.length})
                </span>
                <Button
                  type="button"
                  variant="secondary"
                  style={{ padding: "8px 12px", fontSize: "12px" }}
                  onClick={handleAddTestCaseRow}
                >
                  + Add Test Case
                </Button>
              </div>

              {chTestCases.map((tc, idx) => (
                <div
                  key={idx}
                  style={{
                    border: "1px solid #292e3d",
                    borderRadius: "8px",
                    padding: "12px",
                    marginBottom: "10px",
                    background: "#141824",
                  }}
                >
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "1fr 1fr 110px 110px auto",
                      gap: "10px",
                      alignItems: "end",
                    }}
                  >
                    <div>
                      <label className="da-input-label" style={{ fontSize: "12px" }}>
                        Input (stdin / args)
                      </label>
                      <textarea
                        rows={2}
                        value={tc.input}
                        onChange={(e) =>
                          handleUpdateTestCaseField(idx, "input", e.target.value)
                        }
                        className="da-input"
                        style={{ minHeight: "42px", fontFamily: "Consolas, monospace" }}
                      />
                    </div>
                    <div>
                      <label className="da-input-label" style={{ fontSize: "12px" }}>
                        Expected Output
                      </label>
                      <textarea
                        rows={2}
                        value={tc.expected_output}
                        onChange={(e) =>
                          handleUpdateTestCaseField(
                            idx,
                            "expected_output",
                            e.target.value
                          )
                        }
                        className="da-input"
                        style={{ minHeight: "42px", fontFamily: "Consolas, monospace" }}
                      />
                    </div>
                    <div>
                      <label className="da-input-label" style={{ fontSize: "12px" }}>
                        Points
                      </label>
                      <input
                        type="number"
                        min="1"
                        value={tc.points}
                        onChange={(e) =>
                          handleUpdateTestCaseField(
                            idx,
                            "points",
                            Number(e.target.value)
                          )
                        }
                        className="da-input"
                      />
                    </div>
                    <div>
                      <label className="da-input-label" style={{ fontSize: "12px" }}>
                        Visibility
                      </label>
                      <select
                        value={tc.is_hidden ? "hidden" : "public"}
                        onChange={(e) =>
                          handleUpdateTestCaseField(
                            idx,
                            "is_hidden",
                            e.target.value === "hidden"
                          )
                        }
                        className="da-input"
                      >
                        <option value="public">Public</option>
                        <option value="hidden">Hidden</option>
                      </select>
                    </div>
                    <Button
                      type="button"
                      variant="danger"
                      style={{ padding: "10px 12px", fontSize: "12px" }}
                      disabled={chTestCases.length <= 1}
                      onClick={() => handleRemoveTestCaseRow(idx)}
                    >
                      Remove
                    </Button>
                  </div>
                </div>
              ))}
            </div>

            <div style={{ display: "flex", gap: "10px", marginTop: "16px" }}>
              <Button
                type="button"
                variant="secondary"
                onClick={() => setShowAddChallenge(false)}
              >
                Cancel
              </Button>
              <Button type="submit" isLoading={savingChallenge}>
                Save Challenge
              </Button>
            </div>
          </form>
        )}

        {challenges.length === 0 ? (
          <p style={{ color: "#929bb1" }}>
            No challenges added yet. Add at least one challenge with test cases
            before publishing.
          </p>
        ) : (
          challenges.map((c) => (
            <div
              key={c.id}
              style={{
                borderTop: "1px solid #292e3d",
                padding: "18px 0",
              }}
            >
              {editingChallengeId === c.id ? (
                <div style={{ display: "grid", gap: "12px" }}>
                  <Input
                    label="Title"
                    value={editChTitle}
                    onChange={(e) => setEditChTitle(e.target.value)}
                  />
                  <Input
                    label="Order Index"
                    type="number"
                    min="0"
                    value={editChOrder}
                    onChange={(e) => setEditChOrder(e.target.value)}
                  />
                  <textarea
                    rows={3}
                    value={editChDesc}
                    onChange={(e) => setEditChDesc(e.target.value)}
                    className="da-input"
                  />
                  <Input
                    label="Constraints"
                    value={editChConstraints}
                    onChange={(e) => setEditChConstraints(e.target.value)}
                  />
                  <textarea
                    rows={5}
                    value={editChStarter}
                    onChange={(e) => setEditChStarter(e.target.value)}
                    className="da-input"
                    style={{ fontFamily: "Consolas, monospace" }}
                  />
                  <div style={{ display: "flex", gap: "8px" }}>
                    <Button
                      variant="secondary"
                      onClick={() => setEditingChallengeId(null)}
                    >
                      Cancel
                    </Button>
                    <Button
                      isLoading={savingChallenge}
                      onClick={() => handleSaveChallengeEdit(c.id)}
                    >
                      Save Challenge
                    </Button>
                  </div>
                </div>
              ) : (
                <>
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "flex-start",
                      gap: "12px",
                    }}
                  >
                    <div>
                      <h4>
                        #{c.order_index + 1} · {c.title}
                      </h4>
                      <p
                        style={{
                          color: "#cbd5e1",
                          fontSize: "13px",
                          margin: "6px 0",
                          whiteSpace: "pre-wrap",
                        }}
                      >
                        {c.description}
                      </p>
                      {c.constraints && (
                        <p style={{ color: "#929bb1", fontSize: "12px" }}>
                          Constraints: {c.constraints}
                        </p>
                      )}
                    </div>
                    {isDraft && (
                      <div style={{ display: "flex", gap: "8px" }}>
                        <Button
                          variant="secondary"
                          style={{ padding: "8px 12px", fontSize: "12px" }}
                          onClick={() => startEditChallenge(c)}
                        >
                          Edit
                        </Button>
                        <Button
                          variant="danger"
                          style={{ padding: "8px 12px", fontSize: "12px" }}
                          onClick={() => handleDeleteChallenge(c.id, c.title)}
                        >
                          Delete
                        </Button>
                      </div>
                    )}
                  </div>

                  {c.starter_code && (
                    <pre
                      style={{
                        background: "#090d16",
                        border: "1px solid #292e3d",
                        borderRadius: "8px",
                        padding: "12px",
                        marginTop: "10px",
                        fontSize: "12px",
                        overflowX: "auto",
                        color: "#d9e1f5",
                      }}
                    >
                      {c.starter_code}
                    </pre>
                  )}

                  <div
                    style={{
                      display: "grid",
                      gap: "8px",
                      marginTop: "12px",
                    }}
                  >
                    {c.test_cases.map((tc, tcIdx) => (
                      <div
                        key={tc.id}
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: "12px",
                          background: "#0f1420",
                          border: "1px solid #252b39",
                          borderRadius: "8px",
                          padding: "10px 14px",
                          fontSize: "12px",
                        }}
                      >
                        <div>
                          <strong>Case {tcIdx + 1}:</strong>{" "}
                          <code>in={JSON.stringify(tc.input)}</code> →{" "}
                          <code>out={JSON.stringify(tc.expected_output)}</code>
                        </div>
                        <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                          <span>{tc.points} pts</span>
                          <span
                            className={`status ${
                              tc.is_hidden ? "draft" : "active-status"
                            }`}
                          >
                            {tc.is_hidden ? "Hidden" : "Public"}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </>
              )}
            </div>
          ))
        )}
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h3>Candidate Attempts</h3>
          <span>Inspect evaluation results and AI transcripts</span>
        </div>
        {attempts.length === 0 ? (
          <p style={{ color: "#929bb1" }}>
            No candidates have attempted this assessment yet.
          </p>
        ) : (
          attempts.map((att) => (
            <div className="assessment" key={att.id}>
              <div>
                <h4>{att.candidate_name}</h4>
                <p>
                  {att.candidate_email} · Score: {att.score}/{att.total_points} ·
                  Started: {new Date(att.started_at).toLocaleString()}
                </p>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                <span
                  className={`status ${
                    att.status === "submitted"
                      ? "active-status"
                      : att.status === "in_progress"
                      ? "completed"
                      : "draft"
                  }`}
                >
                  {att.status}
                </span>
                <Button
                  variant="secondary"
                  style={{ padding: "8px 12px", fontSize: "12px" }}
                  onClick={() =>
                    navigate(`/assessments/${assessment.id}/attempts/${att.id}`)
                  }
                >
                  Inspect Attempt
                </Button>
              </div>
            </div>
          ))
        )}
      </section>
    </>
  );
}

export default AssessmentDetail;
