import { useEffect, useRef, useState, type FormEvent } from "react";
import Button from "./Button";
import { ApiError } from "../services/api";
import {
  askDebugQuestion,
  getDebugSession,
  startDebugSession,
  type DebugSessionResponse,
} from "../services/candidate";

interface GuidedDebugPanelProps {
  assessmentId: string;
  challengeId: string;
  challengeTitle: string;
  codeContext: string;
  latestRunError: string;
  sessionActive: boolean;
}

function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `dbg-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

export default function GuidedDebugPanel({
  assessmentId,
  challengeId,
  challengeTitle,
  codeContext,
  latestRunError,
  sessionActive,
}: GuidedDebugPanelProps) {
  const [debugSession, setDebugSession] =
    useState<DebugSessionResponse | null>(null);
  const [loadingSession, setLoadingSession] = useState(true);
  const [initError, setInitError] = useState("");

  const [question, setQuestion] = useState("");
  const [errorContext, setErrorContext] = useState("");
  const [sending, setSending] = useState(false);
  const [askError, setAskError] = useState("");
  const [askNotice, setAskNotice] = useState("");

  // Stable key held across accidental double-submits or transport retries for the current draft inquiry.
  const idempotencyKeyRef = useRef<string>(generateIdempotencyKey());
  const inFlightLockRef = useRef(false);

  useEffect(() => {
    let active = true;
    startDebugSession(assessmentId, challengeId)
      .then((res) => {
        if (active) {
          setDebugSession(res);
          setInitError("");
        }
      })
      .catch((err) => {
        if (active) {
          setInitError(
            err instanceof Error
              ? err.message
              : "Unable to initialize Guided AI Debugging session."
          );
        }
      })
      .finally(() => {
        if (active) setLoadingSession(false);
      });

    return () => {
      active = false;
    };
  }, [assessmentId, challengeId]);

  const codeBytes = new TextEncoder().encode(codeContext).length;
  const maxContextBytes = debugSession?.max_context_bytes ?? 8192;
  const contextTooLarge = codeBytes > maxContextBytes;
  const isExhausted = debugSession?.status === "budget_exhausted";

  const handleQuestionChange = (val: string) => {
    setQuestion(val);
    // Rotate key whenever candidate edits their inquiry after a settled or rejected attempt
    if (!inFlightLockRef.current) {
      idempotencyKeyRef.current = generateIdempotencyKey();
    }
  };

  const handleRefreshSession = async () => {
    setAskError("");
    try {
      const fresh = await getDebugSession(assessmentId, challengeId);
      setDebugSession(fresh);
    } catch (err) {
      setAskError(
        err instanceof Error ? err.message : "Unable to refresh AI session."
      );
    }
  };

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!debugSession || !sessionActive || inFlightLockRef.current || isExhausted) {
      return;
    }

    const trimmedMsg = question.trim();
    if (trimmedMsg.length < 2 || trimmedMsg.length > 1000) {
      setAskError("Your debugging question must be between 2 and 1000 characters.");
      return;
    }
    if (!codeContext.trim()) {
      setAskError("Code editor context cannot be blank when asking the AI coach.");
      return;
    }
    if (contextTooLarge) {
      setAskError(
        `Your code context (${codeBytes} bytes) exceeds the ${maxContextBytes}-byte limit for this challenge.`
      );
      return;
    }

    inFlightLockRef.current = true;
    setSending(true);
    setAskError("");
    setAskNotice("");

    try {
      const res = await askDebugQuestion(
        assessmentId,
        challengeId,
        {
          candidate_message: trimmedMsg,
          code_context: codeContext,
          error_context: errorContext.trim() || null,
        },
        idempotencyKeyRef.current
      );

      setDebugSession((prev) =>
        prev
          ? {
              ...prev,
              status: res.is_budget_exhausted ? "budget_exhausted" : "active",
              ai_requests_used: res.ai_requests_used,
              ai_requests_remaining: res.ai_requests_remaining,
              total_tokens_used: res.total_tokens_used,
              tokens_remaining: res.tokens_remaining,
              interactions: [
                ...prev.interactions.filter(
                  (i) => i.id !== res.interaction_id
                ),
                {
                  id: res.interaction_id,
                  request_index: res.request_index,
                  candidate_message: trimmedMsg,
                  ai_response: res.ai_response,
                  created_at: new Date().toISOString(),
                },
              ],
            }
          : prev
      );

      setQuestion("");
      setErrorContext("");
      setAskNotice(
        `Hint #${res.request_index} received (${res.tokens_billed} tokens billed).`
      );
      idempotencyKeyRef.current = generateIdempotencyKey();
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 429) {
          setDebugSession((prev) =>
            prev ? { ...prev, status: "budget_exhausted" } : prev
          );
          setAskError(
            "AI debugging budget is exhausted for this challenge. You can continue editing code, running tests, and submitting your solution."
          );
          idempotencyKeyRef.current = generateIdempotencyKey();
        } else if (err.status === 409) {
          setAskError(
            "A debugging request is already in flight for this session. Please wait for it to finish."
          );
        } else if (err.status === 422) {
          setAskError(err.message);
          idempotencyKeyRef.current = generateIdempotencyKey();
        } else if (err.status === 503) {
          setAskError(
            "AI debugging service is temporarily unavailable. Your request slot was refunded — you may retry with a fresh inquiry shortly."
          );
          idempotencyKeyRef.current = generateIdempotencyKey();
        } else if (err.status === 504) {
          setAskError(
            "Upstream AI request timed out. Conservative token accounting was applied — review your code or try narrowing your question."
          );
          await handleRefreshSession();
          idempotencyKeyRef.current = generateIdempotencyKey();
        } else {
          setAskError(err.message);
        }
      } else {
        setAskError(
          "Network connection interrupted before response completed. Click Send again to safely retry with the same Idempotency-Key."
        );
      }
    } finally {
      inFlightLockRef.current = false;
      setSending(false);
    }
  };

  if (loadingSession) {
    return (
      <aside className="candidate-instructions">
        <strong>Guided AI Debugging Coach</strong>
        <p style={{ marginTop: "8px" }}>Initializing debugging session...</p>
      </aside>
    );
  }

  if (initError || !debugSession) {
    return (
      <aside className="candidate-instructions">
        <strong>Guided AI Debugging Coach</strong>
        <p className="auth-error" role="alert" style={{ marginTop: "8px" }}>
          {initError || "Guided debugging unavailable."}
        </p>
      </aside>
    );
  }

  const reqRatio = Math.min(
    100,
    Math.round(
      (debugSession.ai_requests_used / Math.max(1, debugSession.max_ai_requests)) *
        100
    )
  );
  const tokRatio = Math.min(
    100,
    Math.round(
      (debugSession.total_tokens_used / Math.max(1, debugSession.max_total_tokens)) *
        100
    )
  );

  return (
    <aside
      className="candidate-instructions"
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "12px",
        margin: 0,
        borderColor: "#34304b",
      }}
      aria-label="Guided AI Debugging Coach"
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: "8px",
        }}
      >
        <div>
          <span className="candidate-eyebrow">GEMINI GUIDED COACH</span>
          <h4 style={{ margin: "4px 0 0", fontSize: "15px" }}>
            {challengeTitle}
          </h4>
        </div>
        <span
          className={`candidate-status ${isExhausted ? "progress" : "done"}`}
        >
          {isExhausted ? "Budget Exhausted" : "Coach Active"}
        </span>
      </div>

      {/* Budget & Request Meters */}
      <div
        style={{
          background: "#090d16",
          border: "1px solid #292e3d",
          borderRadius: "8px",
          padding: "10px 12px",
          fontSize: "12px",
          display: "grid",
          gap: "8px",
        }}
      >
        <div>
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span>AI Requests Remaining</span>
            <strong>
              {debugSession.ai_requests_remaining} / {debugSession.max_ai_requests}
            </strong>
          </div>
          <div
            style={{
              height: "5px",
              background: "#1c2233",
              borderRadius: "4px",
              marginTop: "4px",
              overflow: "hidden",
            }}
          >
            <div
              style={{
                width: `${reqRatio}%`,
                height: "100%",
                background: isExhausted ? "#f2c77b" : "#8b6cf6",
              }}
            />
          </div>
        </div>

        <div>
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span>Token Budget Remaining</span>
            <strong>
              {debugSession.tokens_remaining} / {debugSession.max_total_tokens}
            </strong>
          </div>
          <div
            style={{
              height: "5px",
              background: "#1c2233",
              borderRadius: "4px",
              marginTop: "4px",
              overflow: "hidden",
            }}
          >
            <div
              style={{
                width: `${tokRatio}%`,
                height: "100%",
                background: isExhausted ? "#f2c77b" : "#5ce0ad",
              }}
            />
          </div>
        </div>

        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            color: contextTooLarge ? "#f87171" : "#9da6bb",
          }}
        >
          <span>Editor Context Size</span>
          <span>
            {codeBytes} / {maxContextBytes} bytes
          </span>
        </div>
      </div>

      {/* Transcript History */}
      <div
        style={{
          background: "#090d16",
          border: "1px solid #292e3d",
          borderRadius: "8px",
          padding: "12px",
          maxHeight: "320px",
          overflowY: "auto",
          display: "grid",
          gap: "12px",
        }}
      >
        {debugSession.interactions.length === 0 ? (
          <p style={{ margin: 0, color: "#9da6bb", fontSize: "13px" }}>
            Ask Gemini about error traces, edge cases, or suspicious logic.
            Complete replacement solutions are withheld by assessment rules.
          </p>
        ) : (
          debugSession.interactions.map((item) => (
            <div
              key={item.id}
              style={{
                borderBottom: "1px solid #1d2333",
                paddingBottom: "10px",
                display: "grid",
                gap: "6px",
              }}
            >
              <div style={{ fontSize: "11px", color: "#8c79d9" }}>
                Inquiry #{item.request_index} ·{" "}
                {new Date(item.created_at).toLocaleTimeString()}
              </div>
              <div
                style={{
                  background: "#1a1f30",
                  padding: "8px 10px",
                  borderRadius: "7px",
                  fontSize: "13px",
                  color: "#e2e8f0",
                }}
              >
                <strong>You:</strong> {item.candidate_message}
              </div>
              {item.ai_response && (
                <div
                  style={{
                    background: "#151925",
                    borderLeft: "3px solid #8b6cf6",
                    padding: "8px 10px",
                    borderRadius: "7px",
                    fontSize: "13px",
                    color: "#cbd5e1",
                    whiteSpace: "pre-wrap",
                  }}
                >
                  <strong>AI Coach:</strong> {item.ai_response}
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {isExhausted && (
        <p
          role="status"
          style={{
            margin: 0,
            padding: "8px 10px",
            borderRadius: "7px",
            background: "#3b3020",
            color: "#f2c77b",
            fontSize: "12px",
          }}
        >
          AI debugging budget is exhausted for this challenge. Your code editor,
          public test runner, and final submission remain completely unlocked.
        </p>
      )}

      {askError && (
        <p className="auth-error" role="alert" style={{ margin: 0 }}>
          {askError}
        </p>
      )}
      {askNotice && (
        <p role="status" style={{ margin: 0, fontSize: "12px", color: "#8ce0b5" }}>
          {askNotice}
        </p>
      )}

      <form onSubmit={handleSubmit} style={{ display: "grid", gap: "10px" }}>
        <div>
          <label
            htmlFor="debug-question-input"
            style={{ display: "block", fontSize: "12px", color: "#cbd5e1", marginBottom: "4px" }}
          >
            Ask AI Coach about your bug
          </label>
          <textarea
            id="debug-question-input"
            rows={3}
            placeholder="Why does my loop exit early on a single element?"
            value={question}
            onChange={(e) => handleQuestionChange(e.target.value)}
            disabled={!sessionActive || isExhausted || sending}
            maxLength={1000}
            className="da-input"
            style={{ minHeight: "74px", resize: "vertical" }}
          />
        </div>

        <div>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: "4px",
            }}
          >
            <label
              htmlFor="debug-error-input"
              style={{ fontSize: "12px", color: "#9da6bb" }}
            >
              Error / Output Context (Optional)
            </label>
            {latestRunError && (
              <button
                type="button"
                className="candidate-text-button"
                style={{ padding: 0, fontSize: "11px" }}
                onClick={() => setErrorContext(latestRunError.slice(0, 4000))}
              >
                Use latest run error
              </button>
            )}
          </div>
          <textarea
            id="debug-error-input"
            rows={2}
            placeholder="Paste traceback or unexpected output..."
            value={errorContext}
            onChange={(e) => setErrorContext(e.target.value)}
            disabled={!sessionActive || isExhausted || sending}
            maxLength={4096}
            className="da-input"
            style={{ minHeight: "48px", fontSize: "12px", fontFamily: "Consolas, monospace" }}
          />
        </div>

        <Button
          type="submit"
          variant="primary"
          isLoading={sending}
          disabled={
            !sessionActive ||
            isExhausted ||
            question.trim().length < 2 ||
            !codeContext.trim() ||
            contextTooLarge
          }
        >
          Ask AI Coach
        </Button>
      </form>
    </aside>
  );
}
