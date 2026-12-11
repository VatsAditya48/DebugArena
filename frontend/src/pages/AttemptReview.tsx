import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import Button from "../components/Button";
import { type Assessment } from "../services/api";
import {
  getAssessment,
  getRecruiterAttemptDebugTelemetry,
  getRecruiterAttemptDetail,
  listChallengesByAssessment,
  type Challenge,
  type RecruiterAttemptDetail,
  type RecruiterDebugSessionItem,
} from "../services/assessments";
import "../App.css";

function statusClass(status: string): string {
  const s = status.toLowerCase();
  if (s === "passed" || s === "submitted" || s === "completed" || s === "active") {
    return "active-status";
  }
  if (s === "in_progress" || s === "pending") {
    return "completed";
  }
  return "draft";
}

function AttemptReview() {
  const { assessmentId, attemptId } = useParams<{
    assessmentId: string;
    attemptId: string;
  }>();
  const navigate = useNavigate();

  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [challengesById, setChallengesById] = useState<Record<string, Challenge>>({});
  const [attempt, setAttempt] = useState<RecruiterAttemptDetail | null>(null);
  const [debugSessions, setDebugSessions] = useState<RecruiterDebugSessionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!assessmentId || !attemptId) return;
    let active = true;

    Promise.all([
      getAssessment(assessmentId),
      listChallengesByAssessment(assessmentId),
      getRecruiterAttemptDetail(assessmentId, attemptId),
      getRecruiterAttemptDebugTelemetry(assessmentId, attemptId),
    ])
      .then(([asmData, challengeList, detailData, debugData]) => {
        if (!active) return;
        setAssessment(asmData);
        const map: Record<string, Challenge> = {};
        for (const c of challengeList) {
          map[c.id] = c;
        }
        setChallengesById(map);
        setAttempt(detailData);
        setDebugSessions(debugData);
        setError("");
      })
      .catch((err) => {
        if (!active) return;
        setError(
          err instanceof Error ? err.message : "Failed to load attempt review."
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [assessmentId, attemptId]);

  if (loading) {
    return (
      <section className="panel">
        <p style={{ color: "#9da6bb" }}>Loading attempt review...</p>
      </section>
    );
  }

  if (error || !attempt) {
    return (
      <section className="panel">
        <p style={{ color: "#f87171", marginBottom: "14px" }} role="alert">
          {error || "Attempt not found."}
        </p>
        <Button
          variant="secondary"
          onClick={() =>
            navigate(assessmentId ? `/assessments/${assessmentId}` : "/submissions")
          }
        >
          Back
        </Button>
      </section>
    );
  }

  const totalAiRequests = debugSessions.reduce(
    (sum, s) => sum + s.ai_requests_used,
    0
  );
  const totalAiTokens = debugSessions.reduce(
    (sum, s) => sum + s.total_tokens_used,
    0
  );

  return (
    <>
      <header className="topbar">
        <div>
          <div style={{ display: "flex", gap: "8px", marginBottom: "8px", flexWrap: "wrap" }}>
            <Button
              variant="secondary"
              style={{ padding: "6px 12px", fontSize: "12px" }}
              onClick={() =>
                navigate(
                  assessmentId ? `/assessments/${assessmentId}` : "/assessments"
                )
              }
            >
              ← Back to Assessment
            </Button>
            <Button
              variant="secondary"
              style={{ padding: "6px 12px", fontSize: "12px" }}
              onClick={() => navigate("/submissions")}
            >
              All Attempts
            </Button>
          </div>
          <h2>Attempt Review — {attempt.candidate_name}</h2>
          <p>
            {assessment?.title ?? "Assessment"} · {attempt.candidate_email} · Mode:{" "}
            {assessment?.mode === "guided_debugging"
              ? "Guided AI Debugging"
              : "Standard"}
          </p>
        </div>
        <span className={`status ${statusClass(attempt.status)}`}>
          {attempt.status}
        </span>
      </header>

      <section className="stats">
        <div className="stat-card">
          <p>Score</p>
          <h2>
            {attempt.score} / {attempt.total_points}
          </h2>
          <span>Points earned</span>
        </div>
        <div className="stat-card">
          <p>Submissions</p>
          <h2>{attempt.submissions.length}</h2>
          <span>Evaluated code pushes</span>
        </div>
        <div className="stat-card">
          <p>AI Requests</p>
          <h2>
            {assessment?.mode === "guided_debugging" || debugSessions.length > 0
              ? totalAiRequests
              : "N/A"}
          </h2>
          <span>Guided AI interactions</span>
        </div>
        <div className="stat-card">
          <p>AI Tokens Used</p>
          <h2>
            {assessment?.mode === "guided_debugging" || debugSessions.length > 0
              ? totalAiTokens.toLocaleString()
              : "N/A"}
          </h2>
          <span>Total billed tokens</span>
        </div>
      </section>

      <section className="panel" style={{ marginBottom: "22px" }}>
        <div className="panel-heading">
          <h3>Attempt Timeline</h3>
          <span>Attempt ID: {attempt.id}</span>
        </div>
        <p style={{ color: "#b6bfd4", fontSize: "13px" }}>
          Started: {new Date(attempt.started_at).toLocaleString()} · Completed:{" "}
          {attempt.completed_at
            ? new Date(attempt.completed_at).toLocaleString()
            : "Not yet finished"}
        </p>
      </section>

      <section className="panel" style={{ marginBottom: "22px" }}>
        <div className="panel-heading">
          <h3>Code Submissions & Test Evaluation</h3>
          <span>Full public and hidden test case breakdown (recruiter view)</span>
        </div>

        {attempt.submissions.length === 0 ? (
          <p style={{ color: "#9da6bb" }}>
            No code submissions have been recorded for this attempt yet.
          </p>
        ) : (
          <div style={{ display: "grid", gap: "18px" }}>
            {attempt.submissions.map((sub, idx) => {
              const challengeTitle =
                challengesById[sub.challenge_id]?.title ??
                `Challenge ${sub.challenge_id.slice(0, 8)}`;

              return (
                <div
                  key={sub.id}
                  style={{
                    background: "#131722",
                    border: "1px solid #262c3d",
                    borderRadius: "12px",
                    padding: "16px",
                    display: "grid",
                    gap: "12px",
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: "10px",
                    }}
                  >
                    <div>
                      <h4 style={{ margin: 0, color: "#eef2ff" }}>
                        Submission #{idx + 1} · {challengeTitle}
                      </h4>
                      <p style={{ margin: "4px 0 0", fontSize: "12px", color: "#9da6bb" }}>
                        Language: {sub.language} · Passed: {sub.passed_test_cases}/
                        {sub.total_test_cases} · Runtime:{" "}
                        {sub.runtime_ms !== null ? `${sub.runtime_ms} ms` : "—"} ·
                        Submitted: {new Date(sub.submitted_at).toLocaleString()}
                      </p>
                    </div>
                    <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                      <span className="status completed">{sub.score} pts</span>
                      <span className={`status ${statusClass(sub.status)}`}>
                        {sub.status}
                      </span>
                    </div>
                  </div>

                  <div>
                    <strong style={{ fontSize: "12px", color: "#cbd5e1" }}>
                      Submitted Code
                    </strong>
                    <pre
                      style={{
                        background: "#090d16",
                        border: "1px solid #292e3d",
                        borderRadius: "8px",
                        padding: "12px",
                        marginTop: "6px",
                        fontSize: "12px",
                        overflowX: "auto",
                        color: "#e2e8f0",
                        maxHeight: "320px",
                      }}
                    >
                      {sub.submitted_code}
                    </pre>
                  </div>

                  <div>
                    <strong style={{ fontSize: "12px", color: "#cbd5e1" }}>
                      Test Case Results ({sub.test_case_results.length})
                    </strong>
                    <div style={{ display: "grid", gap: "8px", marginTop: "8px" }}>
                      {sub.test_case_results.map((tc, tcIdx) => (
                        <div
                          key={tc.test_case_id || tcIdx}
                          style={{
                            background: "#0b0f19",
                            border: "1px solid #252b3b",
                            borderRadius: "8px",
                            padding: "10px 12px",
                            fontSize: "12px",
                            fontFamily: "Consolas, monospace",
                          }}
                        >
                          <div
                            style={{
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "center",
                              flexWrap: "wrap",
                              gap: "8px",
                              marginBottom: "6px",
                            }}
                          >
                            <strong>
                              Case #{tcIdx + 1} ·{" "}
                              {tc.is_hidden ? "Hidden Test" : "Public Test"}
                            </strong>
                            <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                              <span>{tc.points_awarded} pts</span>
                              {tc.execution_time_ms !== null && (
                                <span>{tc.execution_time_ms} ms</span>
                              )}
                              <span className={`status ${statusClass(tc.status)}`}>
                                {tc.status}
                              </span>
                            </div>
                          </div>
                          <div>Input: {JSON.stringify(tc.input)}</div>
                          <div>Expected: {JSON.stringify(tc.expected_output)}</div>
                          <div>Actual: {JSON.stringify(tc.actual_output)}</div>
                          {tc.error_message && (
                            <div style={{ color: "#f87171", whiteSpace: "pre-wrap" }}>
                              Error: {tc.error_message}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h3>Guided AI Debugging Transcripts</h3>
          <span>Prompt history, usage accounting, and leakage telemetry</span>
        </div>

        {debugSessions.length === 0 ? (
          <p style={{ color: "#9da6bb" }}>
            {assessment?.mode === "guided_debugging"
              ? "The candidate has not started a Guided AI Debugging session on this attempt yet."
              : "No Guided AI Debugging telemetry (standard assessment mode)."}
          </p>
        ) : (
          <div style={{ display: "grid", gap: "18px" }}>
            {debugSessions.map((session) => (
              <div
                key={session.session_id}
                style={{
                  background: "#131722",
                  border: "1px solid #262c3d",
                  borderRadius: "12px",
                  padding: "16px",
                  display: "grid",
                  gap: "12px",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: "10px",
                  }}
                >
                  <div>
                    <h4 style={{ margin: 0, color: "#eef2ff" }}>
                      {session.challenge_title}
                    </h4>
                    <p style={{ margin: "4px 0 0", fontSize: "12px", color: "#9da6bb" }}>
                      Session: {session.session_id} · Requests used:{" "}
                      {session.ai_requests_used} · Tokens used:{" "}
                      {session.total_tokens_used.toLocaleString()}
                    </p>
                  </div>
                  <span className={`status ${statusClass(session.status)}`}>
                    {session.status}
                  </span>
                </div>

                {session.interactions.length === 0 ? (
                  <p style={{ color: "#9da6bb", fontSize: "13px" }}>
                    Session initialized, no AI questions submitted yet.
                  </p>
                ) : (
                  <div style={{ display: "grid", gap: "10px" }}>
                    {session.interactions.map((item) => (
                      <div
                        key={item.id}
                        style={{
                          background: "#0b0f19",
                          border: `1px solid ${
                            item.leakage_detected ? "#b91c1c" : "#252b3b"
                          }`,
                          borderRadius: "10px",
                          padding: "12px 14px",
                          display: "grid",
                          gap: "8px",
                          fontSize: "13px",
                        }}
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
                          <strong>Interaction #{item.request_index}</strong>
                          <div
                            style={{
                              display: "flex",
                              gap: "8px",
                              alignItems: "center",
                              flexWrap: "wrap",
                              fontSize: "12px",
                              color: "#9da6bb",
                            }}
                          >
                            {item.leakage_detected && (
                              <span
                                style={{
                                  background: "#7f1d1d",
                                  color: "#fecaca",
                                  padding: "2px 8px",
                                  borderRadius: "999px",
                                  fontWeight: 600,
                                }}
                              >
                                Leakage Redacted
                              </span>
                            )}
                            <span>Model: {item.model_id || "—"}</span>
                            <span>
                              Tokens: {item.total_tokens} ({item.prompt_tokens} in /{" "}
                              {item.completion_tokens} out)
                            </span>
                            <span>
                              {item.duration_ms !== null
                                ? `${item.duration_ms} ms`
                                : "—"}
                            </span>
                            <span
                              className={`status ${statusClass(item.request_status)}`}
                            >
                              {item.request_status}
                            </span>
                          </div>
                        </div>

                        <div>
                          <span style={{ color: "#93c5fd", fontWeight: 600 }}>
                            Candidate Question:
                          </span>
                          <p style={{ margin: "4px 0 0", whiteSpace: "pre-wrap" }}>
                            {item.candidate_message}
                          </p>
                        </div>

                        {item.error_context && (
                          <div>
                            <span style={{ color: "#fca5a5", fontWeight: 600 }}>
                              Attached Error Context:
                            </span>
                            <pre
                              style={{
                                background: "#060911",
                                border: "1px solid #292e3d",
                                borderRadius: "6px",
                                padding: "8px",
                                margin: "4px 0 0",
                                fontSize: "12px",
                                overflowX: "auto",
                              }}
                            >
                              {item.error_context}
                            </pre>
                          </div>
                        )}

                        <div>
                          <span style={{ color: "#8ce0b5", fontWeight: 600 }}>
                            AI Coach Response:
                          </span>
                          <p style={{ margin: "4px 0 0", whiteSpace: "pre-wrap" }}>
                            {item.ai_response || "No final AI response recorded."}
                          </p>
                        </div>

                        <details style={{ fontSize: "12px", color: "#9da6bb" }}>
                          <summary style={{ cursor: "pointer" }}>
                            Code Context & Technical Metadata
                          </summary>
                          <div style={{ marginTop: "8px", display: "grid", gap: "8px" }}>
                            <div>
                              Prompt Version: {item.prompt_version || "—"} · Idempotency
                              Key: <code>{item.idempotency_key || "—"}</code> ·{" "}
                              {new Date(item.created_at).toLocaleString()}
                            </div>
                            <pre
                              style={{
                                background: "#060911",
                                border: "1px solid #292e3d",
                                borderRadius: "6px",
                                padding: "8px",
                                overflowX: "auto",
                                maxHeight: "220px",
                              }}
                            >
                              {item.code_context}
                            </pre>
                            {item.raw_ai_response &&
                              item.raw_ai_response !== item.ai_response && (
                                <div>
                                  <strong>Raw Unredacted Provider Output:</strong>
                                  <pre
                                    style={{
                                      background: "#1b1014",
                                      border: "1px solid #7f1d1d",
                                      borderRadius: "6px",
                                      padding: "8px",
                                      overflowX: "auto",
                                      whiteSpace: "pre-wrap",
                                      color: "#fecaca",
                                    }}
                                  >
                                    {item.raw_ai_response}
                                  </pre>
                                </div>
                              )}
                          </div>
                        </details>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>
    </>
  );
}

export default AttemptReview;
