import { useEffect, useRef, useState } from "react";
import Button from "../components/Button";
import GuidedDebugPanel from "../components/GuidedDebugPanel";
import { ApiError } from "../services/api";
import {
  finishAssessment,
  getAssessmentSession,
  listCandidateAssessments,
  runChallengeCode,
  startOrResumeAssessment,
  submitChallengeSolution,
  type AssessmentFinishResponse,
  type AssessmentSessionResponse,
  type CandidateAssessmentListItem,
  type RunCodeResponse,
  type SubmissionResponse,
} from "../services/candidate";
import "../styles/CandidatePortal.css";

const ACTIVE_ASSESSMENT_KEY = "debugarena_active_assessment_id";

function draftStorageKey(attemptId: string, challengeId: string): string {
  return `debugarena_draft_${attemptId}_${challengeId}`;
}

function normalizeRuntimeLanguage(raw: string): string {
  const lower = raw.trim().toLowerCase();
  if (lower.includes("javascript") || lower === "js" || lower.includes("node")) {
    return "javascript";
  }
  return "python";
}

function formatSeconds(totalSeconds: number): string {
  const clamped = Math.max(0, totalSeconds);
  const mins = Math.floor(clamped / 60);
  const secs = clamped % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export default function CandidatePortal() {
  const [items, setItems] = useState<CandidateAssessmentListItem[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState("");
  const [tab, setTab] = useState<"overview" | "assessments" | "results">(
    "overview"
  );

  // Active assessment workspace state
  const [session, setSession] = useState<AssessmentSessionResponse | null>(null);
  const [activeChallengeId, setActiveChallengeId] = useState<string>("");
  const [codeByChallenge, setCodeByChallenge] = useState<Record<string, string>>(
    {}
  );
  const [customInput, setCustomInput] = useState("");
  const [useCustomInput, setUseCustomInput] = useState(false);

  // Timer anchor synced to server remaining time
  const targetEndMsRef = useRef<number>(0);
  const [secondsLeft, setSecondsLeft] = useState<number>(0);

  // Execution & evaluation results per challenge
  const [runResult, setRunResult] = useState<RunCodeResponse | null>(null);
  const [submissionsByChallenge, setSubmissionsByChallenge] = useState<
    Record<string, SubmissionResponse>
  >({});
  const [latestErrorsByChallenge, setLatestErrorsByChallenge] = useState<
    Record<string, string>
  >({});
  const [finishResult, setFinishResult] =
    useState<AssessmentFinishResponse | null>(null);

  const [startingId, setStartingId] = useState<string | null>(null);
  const [runningCode, setRunningCode] = useState(false);
  const [submittingCode, setSubmittingCode] = useState(false);
  const [finishing, setFinishing] = useState(false);
  const [workspaceError, setWorkspaceError] = useState("");
  const [workspaceNotice, setWorkspaceNotice] = useState("");

  const initializeSessionWorkspace = (loaded: AssessmentSessionResponse) => {
    setSession(loaded);
    setFinishResult(null);
    setRunResult(null);
    setWorkspaceError("");
    setWorkspaceNotice("");

    const initialDrafts: Record<string, string> = {};
    for (const ch of loaded.challenges) {
      const saved = sessionStorage.getItem(
        draftStorageKey(loaded.attempt_id, ch.id)
      );
      initialDrafts[ch.id] = saved !== null ? saved : ch.starter_code || "";
    }
    setCodeByChallenge(initialDrafts);

    if (loaded.challenges.length > 0) {
      setActiveChallengeId(loaded.challenges[0].id);
    } else {
      setActiveChallengeId("");
    }

    targetEndMsRef.current = Date.now() + loaded.time_remaining_seconds * 1000;
    setSecondsLeft(loaded.time_remaining_seconds);

    if (loaded.status === "in_progress") {
      sessionStorage.setItem(ACTIVE_ASSESSMENT_KEY, loaded.assessment_id);
    } else {
      sessionStorage.removeItem(ACTIVE_ASSESSMENT_KEY);
    }
  };

  // Load candidate assessments & resume any in-progress session across accidental refresh
  useEffect(() => {
    let active = true;
    const savedActiveId = sessionStorage.getItem(ACTIVE_ASSESSMENT_KEY);

    listCandidateAssessments()
      .then(async (data) => {
        if (!active) return;
        setItems(data);

        if (savedActiveId) {
          const match = data.find(
            (x) => x.id === savedActiveId && x.attempt_status === "in_progress"
          );
          if (match) {
            try {
              const resumed = await getAssessmentSession(savedActiveId);
              if (active && resumed.status === "in_progress") {
                initializeSessionWorkspace(resumed);
              }
            } catch {
              sessionStorage.removeItem(ACTIVE_ASSESSMENT_KEY);
            }
          } else {
            sessionStorage.removeItem(ACTIVE_ASSESSMENT_KEY);
          }
        }
      })
      .catch((err) => {
        if (active) {
          setListError(
            err instanceof Error
              ? err.message
              : "Unable to load published assessments."
          );
        }
      })
      .finally(() => {
        if (active) setLoadingList(false);
      });

    return () => {
      active = false;
    };
  }, []);

  // Server-anchored countdown ticker + window focus resynchronization
  useEffect(() => {
    if (!session || session.status !== "in_progress") return;
    let active = true;
    const activeAssessmentId = session.assessment_id;

    const interval = window.setInterval(() => {
      const remaining = Math.max(
        0,
        Math.floor((targetEndMsRef.current - Date.now()) / 1000)
      );
      setSecondsLeft(remaining);
      if (remaining === 0) {
        getAssessmentSession(activeAssessmentId)
          .then((fresh) => {
            if (!active) return;
            setSession(fresh);
            targetEndMsRef.current =
              Date.now() + fresh.time_remaining_seconds * 1000;
            setSecondsLeft(fresh.time_remaining_seconds);
            if (fresh.status !== "in_progress") {
              sessionStorage.removeItem(ACTIVE_ASSESSMENT_KEY);
              setWorkspaceError(
                `Assessment session ended (status: ${fresh.status}).`
              );
            }
          })
          .catch(() => {
            // Keep UI stable if temporary network error occurs on expiry sync.
          });
      }
    }, 1000);

    const handleVisibilityOrFocus = () => {
      if (document.visibilityState === "hidden") return;
      getAssessmentSession(activeAssessmentId)
        .then((fresh) => {
          if (!active) return;
          targetEndMsRef.current =
            Date.now() + fresh.time_remaining_seconds * 1000;
          setSecondsLeft(fresh.time_remaining_seconds);
          if (fresh.status !== session.status) {
            setSession(fresh);
            if (fresh.status !== "in_progress") {
              sessionStorage.removeItem(ACTIVE_ASSESSMENT_KEY);
            }
          }
        })
        .catch(() => {});
    };

    window.addEventListener("focus", handleVisibilityOrFocus);
    document.addEventListener("visibilitychange", handleVisibilityOrFocus);
    return () => {
      active = false;
      window.clearInterval(interval);
      window.removeEventListener("focus", handleVisibilityOrFocus);
      document.removeEventListener("visibilitychange", handleVisibilityOrFocus);
    };
  }, [session]);

  const refreshAssessmentList = async () => {
    try {
      const data = await listCandidateAssessments();
      setItems(data);
    } catch {
      // Leave current list intact if refresh fails transiently.
    }
  };

  const handleStartOrContinue = async (item: CandidateAssessmentListItem) => {
    setListError("");
    setStartingId(item.id);
    try {
      const loaded = await startOrResumeAssessment(item.id);
      initializeSessionWorkspace(loaded);
    } catch (err) {
      setListError(
        err instanceof Error ? err.message : "Unable to start assessment."
      );
      await refreshAssessmentList();
    } finally {
      setStartingId(null);
    }
  };

  const handleExitWorkspace = async () => {
    sessionStorage.removeItem(ACTIVE_ASSESSMENT_KEY);
    setSession(null);
    setFinishResult(null);
    setWorkspaceError("");
    setWorkspaceNotice("");
    await refreshAssessmentList();
  };

  const handleCodeChange = (newCode: string) => {
    if (!session || !activeChallengeId) return;
    setCodeByChallenge((prev) => ({ ...prev, [activeChallengeId]: newCode }));
    sessionStorage.setItem(
      draftStorageKey(session.attempt_id, activeChallengeId),
      newCode
    );
  };

  const handleResetToStarter = () => {
    if (!session || !activeChallenge) return;
    const starter = activeChallenge.starter_code || "";
    handleCodeChange(starter);
    setWorkspaceNotice("Editor reset to starter code.");
  };

  const activeChallenge =
    session?.challenges.find((c) => c.id === activeChallengeId) || null;
  const activeCode = activeChallenge ? codeByChallenge[activeChallenge.id] ?? "" : "";
  const activeSubmission = activeChallenge
    ? submissionsByChallenge[activeChallenge.id] || null
    : null;
  const latestRunError = activeChallenge
    ? latestErrorsByChallenge[activeChallenge.id] || ""
    : "";

  const handleRunCode = async () => {
    if (!session || !activeChallenge || runningCode) return;
    if (!activeCode.trim()) {
      setWorkspaceError("Please enter source code before running.");
      return;
    }

    setWorkspaceError("");
    setWorkspaceNotice("");
    setRunningCode(true);

    try {
      const res = await runChallengeCode(session.assessment_id, activeChallenge.id, {
        language: normalizeRuntimeLanguage(session.language),
        source_code: activeCode,
        custom_input: useCustomInput ? customInput : null,
      });
      setRunResult(res);

      const errLines = res.results
        .filter((r) => !r.passed && (r.error_message || r.stderr))
        .map((r) => r.error_message || r.stderr || "")
        .filter(Boolean);
      if (errLines.length > 0) {
        setLatestErrorsByChallenge((prev) => ({
          ...prev,
          [activeChallenge.id]: errLines[0],
        }));
      } else {
        setLatestErrorsByChallenge((prev) => {
          const copy = { ...prev };
          delete copy[activeChallenge.id];
          return copy;
        });
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 503) {
        setWorkspaceError(
          "Code execution service is temporarily unavailable (Docker daemon offline). Please try again shortly."
        );
      } else if (err instanceof ApiError && err.status === 403) {
        setWorkspaceError(err.message);
        await refreshAssessmentList();
      } else {
        setWorkspaceError(
          err instanceof Error ? err.message : "Code execution failed."
        );
      }
    } finally {
      setRunningCode(false);
    }
  };

  const handleSubmitChallenge = async () => {
    if (!session || !activeChallenge || submittingCode) return;
    if (!activeCode.trim()) {
      setWorkspaceError("Please enter source code before submitting.");
      return;
    }

    setWorkspaceError("");
    setWorkspaceNotice("");
    setSubmittingCode(true);

    try {
      const res = await submitChallengeSolution(
        session.assessment_id,
        activeChallenge.id,
        {
          submitted_code: activeCode,
          language: normalizeRuntimeLanguage(session.language),
        }
      );
      setSubmissionsByChallenge((prev) => ({
        ...prev,
        [activeChallenge.id]: res,
      }));
      setWorkspaceNotice(
        `Submitted "${activeChallenge.title}": scored ${res.score} pts (${res.passed_test_cases}/${res.total_test_cases} test cases passed).`
      );
      const freshSession = await getAssessmentSession(session.assessment_id);
      setSession((prev) =>
        prev
          ? {
              ...prev,
              score: freshSession.score,
              total_points: freshSession.total_points,
              status: freshSession.status,
            }
          : freshSession
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 503) {
        setWorkspaceError(
          "Evaluation failed: Docker execution worker is currently unavailable."
        );
      } else {
        setWorkspaceError(
          err instanceof Error ? err.message : "Submission failed."
        );
      }
    } finally {
      setSubmittingCode(false);
    }
  };

  const handleFinishAssessment = async () => {
    if (!session || finishing) return;
    if (
      !window.confirm(
        "Finish and finalize your assessment? You will not be able to submit further changes."
      )
    ) {
      return;
    }

    setWorkspaceError("");
    setWorkspaceNotice("");
    setFinishing(true);
    try {
      const result = await finishAssessment(session.assessment_id);
      setFinishResult(result);
      sessionStorage.removeItem(ACTIVE_ASSESSMENT_KEY);
      for (const ch of session.challenges) {
        sessionStorage.removeItem(draftStorageKey(session.attempt_id, ch.id));
      }
      setSession((prev) =>
        prev
          ? {
              ...prev,
              status: result.status,
              score: result.score,
              total_points: result.total_points,
              completed_at: result.completed_at,
              time_remaining_seconds: 0,
            }
          : prev
      );
      await refreshAssessmentList();
    } catch (err) {
      setWorkspaceError(
        err instanceof Error ? err.message : "Failed to finalize assessment."
      );
    } finally {
      setFinishing(false);
    }
  };

  // Active assessment workspace view
  if (session) {
    const isSessionActive = session.status === "in_progress";
    const isGuided = session.mode === "guided_debugging";

    return (
      <section className="candidate-content">
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "12px",
            flexWrap: "wrap",
          }}
        >
          <button
            type="button"
            className="candidate-back"
            onClick={handleExitWorkspace}
          >
            ← Back to assessments
          </button>

          <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
            <span className="candidate-pill">
              {isGuided ? "Guided AI Debugging" : "Standard Mode"}
            </span>
            <span className="candidate-pill">
              Score: {session.score} / {session.total_points} pts
            </span>
            <span
              className={`candidate-status ${
                !isSessionActive
                  ? "done"
                  : secondsLeft <= 300
                  ? "progress"
                  : ""
              }`}
              aria-live="polite"
            >
              {isSessionActive
                ? `Time Left: ${formatSeconds(secondsLeft)}`
                : `Status: ${session.status}`}
            </span>
          </div>
        </div>

        <div className="candidate-page-heading">
          <div>
            <span className="candidate-eyebrow">
              {session.language} · {session.difficulty.toUpperCase()}
            </span>
            <h2>{session.title}</h2>
            {session.description && <p>{session.description}</p>}
          </div>
          {isSessionActive && (
            <Button
              variant="primary"
              isLoading={finishing}
              onClick={handleFinishAssessment}
            >
              Finish Assessment
            </Button>
          )}
        </div>

        {finishResult && (
          <div
            className="candidate-instructions"
            style={{ borderColor: "#17392e", background: "#11221e" }}
            role="status"
          >
            <strong>Assessment Finalized</strong>
            <p>
              Final Score: <strong>{finishResult.score}</strong> /{" "}
              {finishResult.total_points} points · Completed at{" "}
              {new Date(finishResult.completed_at).toLocaleString()}
            </p>
          </div>
        )}

        {workspaceError && (
          <p className="auth-error" role="alert" style={{ marginBottom: "12px" }}>
            {workspaceError}
          </p>
        )}
        {workspaceNotice && (
          <p className="candidate-notice" role="status" style={{ color: "#8ce0b5" }}>
            {workspaceNotice}
          </p>
        )}

        {session.challenges.length > 1 && (
          <div className="candidate-tabs">
            {session.challenges.map((ch, idx) => (
              <button
                type="button"
                key={ch.id}
                className={ch.id === activeChallengeId ? "selected" : ""}
                onClick={() => {
                  setActiveChallengeId(ch.id);
                  setRunResult(null);
                  setWorkspaceError("");
                  setWorkspaceNotice("");
                }}
              >
                Challenge {idx + 1}: {ch.title}
                {submissionsByChallenge[ch.id]
                  ? ` (${submissionsByChallenge[ch.id].score} pts)`
                  : ""}
              </button>
            ))}
          </div>
        )}

        {activeChallenge ? (
          <div
            className={
              isGuided
                ? "candidate-workspace-grid candidate-workspace-grid--guided"
                : "candidate-workspace-grid"
            }
          >
            <div style={{ display: "grid", gap: "18px", minWidth: 0 }}>
              <div className="candidate-instructions">
                <strong style={{ fontSize: "16px" }}>
                  {activeChallenge.title}
                </strong>
                <p style={{ whiteSpace: "pre-wrap", marginTop: "8px" }}>
                  {activeChallenge.description}
                </p>
                {activeChallenge.constraints && (
                  <p style={{ color: "#9da6bb", fontSize: "13px", marginTop: "8px" }}>
                    <strong>Constraints:</strong> {activeChallenge.constraints}
                  </p>
                )}

                {activeChallenge.test_cases.length > 0 && (
                  <div style={{ marginTop: "14px" }}>
                    <strong style={{ fontSize: "13px" }}>
                      Public Sample Test Cases ({activeChallenge.test_cases.length})
                    </strong>
                    <div style={{ display: "grid", gap: "8px", marginTop: "8px" }}>
                      {activeChallenge.test_cases.map((tc, i) => (
                        <div
                          key={tc.id}
                          style={{
                            background: "#090d16",
                            border: "1px solid #292e3d",
                            borderRadius: "8px",
                            padding: "10px 12px",
                            fontSize: "12px",
                            fontFamily: "Consolas, monospace",
                          }}
                        >
                          <div>
                            Sample #{i + 1} ({tc.points} pts)
                          </div>
                          <div>Input: {JSON.stringify(tc.input)}</div>
                          <div>Expected: {JSON.stringify(tc.expected_output)}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              <div>
                <div className="candidate-editor-toolbar">
                  <span>
                    Runtime: <strong>{session.language}</strong> (Docker Isolated Sandbox)
                  </span>
                  <button
                    type="button"
                    className="candidate-secondary"
                    style={{ marginLeft: "auto", padding: "6px 10px", fontSize: "12px" }}
                    disabled={!isSessionActive}
                    onClick={handleResetToStarter}
                  >
                    Reset to Starter Code
                  </button>
                </div>

                <textarea
                  className="candidate-code-editor"
                  spellCheck={false}
                  aria-label="Code editor"
                  disabled={!isSessionActive}
                  value={activeCode}
                  onChange={(e) => handleCodeChange(e.target.value)}
                />

                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: "12px",
                    marginTop: "10px",
                    flexWrap: "wrap",
                  }}
                >
                  <label
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: "6px",
                      fontSize: "13px",
                      color: "#aeb5c7",
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={useCustomInput}
                      onChange={(e) => setUseCustomInput(e.target.checked)}
                      disabled={!isSessionActive}
                    />
                    Run with custom input
                  </label>

                  <div
                    className="candidate-editor-actions"
                    style={{ marginTop: 0, marginLeft: "auto" }}
                  >
                    <Button
                      variant="secondary"
                      disabled={!isSessionActive || !activeCode.trim()}
                      isLoading={runningCode}
                      onClick={handleRunCode}
                    >
                      {useCustomInput ? "Run Custom Input" : "Run Public Tests"}
                    </Button>
                    <Button
                      variant="primary"
                      disabled={!isSessionActive || !activeCode.trim()}
                      isLoading={submittingCode}
                      onClick={handleSubmitChallenge}
                    >
                      Submit Solution
                    </Button>
                  </div>
                </div>

                {useCustomInput && (
                  <textarea
                    rows={3}
                    placeholder="Enter custom stdin / function arguments..."
                    value={customInput}
                    onChange={(e) => setCustomInput(e.target.value)}
                    disabled={!isSessionActive}
                    style={{
                      width: "100%",
                      marginTop: "10px",
                      background: "#090d16",
                      color: "#d9e1f5",
                      border: "1px solid #343b4d",
                      borderRadius: "8px",
                      padding: "10px 12px",
                      fontFamily: "Consolas, monospace",
                      fontSize: "13px",
                    }}
                  />
                )}
              </div>

              {runResult && (
                <div className="candidate-instructions">
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                    }}
                  >
                    <strong>
                      Execution Results: {runResult.passed_cases}/
                      {runResult.total_cases} passed ({runResult.status})
                    </strong>
                    <span style={{ fontSize: "12px", color: "#9da6bb" }}>
                      {runResult.overall_execution_time_ms} ms
                    </span>
                  </div>
                  <div style={{ display: "grid", gap: "8px", marginTop: "10px" }}>
                    {runResult.results.map((r, idx) => (
                      <div
                        key={r.test_case_id || idx}
                        style={{
                          background: "#090d16",
                          border: `1px solid ${r.passed ? "#17392e" : "#4b252b"}`,
                          borderRadius: "8px",
                          padding: "10px 12px",
                          fontSize: "12px",
                          fontFamily: "Consolas, monospace",
                        }}
                      >
                        <div>
                          <strong>Case {idx + 1}:</strong>{" "}
                          {r.status.toUpperCase()} ({r.execution_time_ms} ms)
                        </div>
                        <div>Input: {JSON.stringify(r.input)}</div>
                        {r.expected_output !== null && (
                          <div>Expected: {JSON.stringify(r.expected_output)}</div>
                        )}
                        <div>Actual: {JSON.stringify(r.actual_output)}</div>
                        {(r.error_message || r.stderr) && (
                          <div style={{ color: "#f87171", whiteSpace: "pre-wrap" }}>
                            Error: {r.error_message || r.stderr}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {activeSubmission && (
                <div
                  className="candidate-instructions"
                  style={{ borderColor: "#34304b" }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: "8px",
                    }}
                  >
                    <strong>
                      Latest Submission Result ({activeSubmission.status.toUpperCase()})
                    </strong>
                    <span className="candidate-pill">
                      Score: {activeSubmission.score} pts ·{" "}
                      {activeSubmission.passed_test_cases}/
                      {activeSubmission.total_test_cases} passed
                    </span>
                  </div>
                  <div style={{ display: "grid", gap: "8px", marginTop: "10px" }}>
                    {activeSubmission.test_case_results.map((r, idx) => (
                      <div
                        key={r.test_case_id || idx}
                        style={{
                          background: "#090d16",
                          border: "1px solid #292e3d",
                          borderRadius: "8px",
                          padding: "10px 12px",
                          fontSize: "12px",
                          fontFamily: "Consolas, monospace",
                        }}
                      >
                        Public Case {idx + 1}: {r.status.toUpperCase()} (
                        {r.points_awarded} pts)
                        {r.actual_output !== null && (
                          <div>Output: {JSON.stringify(r.actual_output)}</div>
                        )}
                        {r.error_message && (
                          <div style={{ color: "#f87171" }}>
                            Error: {r.error_message}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                  {activeSubmission.total_test_cases >
                    activeSubmission.test_case_results.length && (
                    <p style={{ color: "#9da6bb", fontSize: "12px", marginTop: "8px" }}>
                      {activeSubmission.total_test_cases -
                        activeSubmission.test_case_results.length}{" "}
                      hidden test case(s) were evaluated securely on the server.
                      Individual hidden test details are withheld.
                    </p>
                  )}
                </div>
              )}
            </div>

            {isGuided && (
              <GuidedDebugPanel
                key={activeChallenge.id}
                assessmentId={session.assessment_id}
                challengeId={activeChallenge.id}
                challengeTitle={activeChallenge.title}
                codeContext={activeCode}
                latestRunError={latestRunError}
                sessionActive={isSessionActive}
              />
            )}
          </div>
        ) : (
          <div className="candidate-empty">
            <strong>No challenges available</strong>
            <p>This assessment has no challenges configured.</p>
          </div>
        )}
      </section>
    );
  }

  // Dashboard / Assessments / Results views
  const completedItems = items.filter(
    (x) => x.attempt_status === "submitted" || x.attempt_status === "expired"
  );
  const activeOrPendingItems = items.filter(
    (x) => x.attempt_status === "not_started" || x.attempt_status === "in_progress"
  );

  const renderList = (values: CandidateAssessmentListItem[]) =>
    values.length > 0 ? (
      <div className="candidate-assessment-list">
        {values.map((item) => (
          <article className="candidate-assessment-card" key={item.id}>
            <div className="candidate-card-main">
              <span className="candidate-eyebrow">
                {item.language} · {item.difficulty.toUpperCase()} ·{" "}
                {item.mode === "guided_debugging"
                  ? "GUIDED AI DEBUGGING"
                  : "STANDARD"}
              </span>
              <h4>{item.title}</h4>
              <p>
                {item.duration_minutes} min · {item.challenges_count} challenges ·{" "}
                {item.total_points} total pts
              </p>
            </div>
            <div className="candidate-card-actions">
              <span
                className={`candidate-status ${
                  item.attempt_status === "submitted"
                    ? "done"
                    : item.attempt_status === "in_progress"
                    ? "progress"
                    : ""
                }`}
              >
                {item.attempt_status === "not_started"
                  ? "Available"
                  : item.attempt_status === "in_progress"
                  ? "In progress"
                  : item.attempt_status}
              </span>
              {(item.attempt_status === "not_started" ||
                item.attempt_status === "in_progress") && (
                <Button
                  variant="primary"
                  isLoading={startingId === item.id}
                  onClick={() => handleStartOrContinue(item)}
                >
                  {item.attempt_status === "in_progress"
                    ? "Resume Assessment"
                    : "Start Assessment"}
                </Button>
              )}
              {(item.attempt_status === "submitted" ||
                item.attempt_status === "expired") && (
                <span className="candidate-pill">
                  Score: {item.score ?? 0}/{item.total_points}
                </span>
              )}
            </div>
          </article>
        ))}
      </div>
    ) : (
      <div className="candidate-empty">
        <strong>No assessments available</strong>
        <p>Published assessments assigned to your workspace will appear here.</p>
      </div>
    );

  return (
    <section className="candidate-content">
      <div className="candidate-welcome">
        <div>
          <span className="candidate-eyebrow">YOUR EVALUATION SPACE</span>
          <h2>Welcome back!</h2>
          <p>
            Launch published assessments, execute code in isolated Docker
            sandboxes, and track evaluated scores.
          </p>
        </div>
        <div className="candidate-welcome-mark">DA</div>
      </div>

      <div className="candidate-tabs">
        <button
          type="button"
          className={tab === "overview" ? "selected" : ""}
          onClick={() => setTab("overview")}
        >
          Overview
        </button>
        <button
          type="button"
          className={tab === "assessments" ? "selected" : ""}
          onClick={() => setTab("assessments")}
        >
          Available Assessments
        </button>
        <button
          type="button"
          className={tab === "results" ? "selected" : ""}
          onClick={() => setTab("results")}
        >
          My Results
        </button>
      </div>

      {listError && (
        <p className="auth-error" role="alert" style={{ marginBottom: "14px" }}>
          {listError}
        </p>
      )}

      {loadingList ? (
        <p>Loading your assessments...</p>
      ) : (
        <>
          {tab === "overview" && (
            <>
              <div className="candidate-stats">
                <article>
                  <span>Published</span>
                  <strong>{items.length}</strong>
                </article>
                <article>
                  <span>Ready / In Progress</span>
                  <strong>{activeOrPendingItems.length}</strong>
                </article>
                <article>
                  <span>Completed</span>
                  <strong>{completedItems.length}</strong>
                </article>
              </div>
              <div className="candidate-section-heading">
                <div>
                  <h3>Upcoming Assessments</h3>
                  <p>Start or resume an active technical assessment.</p>
                </div>
                <button
                  type="button"
                  className="candidate-text-button"
                  onClick={() => setTab("assessments")}
                >
                  View all →
                </button>
              </div>
              {renderList(activeOrPendingItems)}
            </>
          )}

          {tab === "assessments" && (
            <>
              <div className="candidate-section-heading">
                <div>
                  <h3>All Published Assessments</h3>
                  <p>All assessments open in your organization.</p>
                </div>
              </div>
              {renderList(items)}
            </>
          )}

          {tab === "results" && (
            <>
              <div className="candidate-section-heading">
                <div>
                  <h3>Evaluated Attempts</h3>
                  <p>Completed and expired assessment scores from the server.</p>
                </div>
              </div>
              {completedItems.length > 0 ? (
                completedItems.map((r) => (
                  <article className="candidate-assessment-card" key={r.id}>
                    <div>
                      <h4>{r.title}</h4>
                      <p>
                        Status: {r.attempt_status} · Score: {r.score ?? 0} /{" "}
                        {r.total_points} pts
                        {r.completed_at
                          ? ` · Finished ${new Date(
                              r.completed_at
                            ).toLocaleString()}`
                          : ""}
                      </p>
                    </div>
                    <span className="candidate-pill">
                      {r.score ?? 0} / {r.total_points} pts
                    </span>
                  </article>
                ))
              ) : (
                <div className="candidate-empty">
                  <strong>No completed assessments yet</strong>
                  <p>Finish an assessment to see your official score here.</p>
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
