import { apiRequest, type AssessmentMode } from "./api";

export interface CandidateAssessmentListItem {
  id: string;
  title: string;
  description: string | null;
  language: string;
  difficulty: string;
  duration_minutes: number;
  question_count: number;
  challenges_count: number;
  mode: AssessmentMode;
  attempt_id: string | null;
  attempt_status:
    | "not_started"
    | "in_progress"
    | "submitted"
    | "expired"
    | "abandoned";
  score: number | null;
  total_points: number;
  started_at: string | null;
  completed_at: string | null;
}

export interface CandidateTestCaseItem {
  id: string;
  input: string;
  expected_output: string;
  points: number;
}

export interface CandidateChallengeItem {
  id: string;
  title: string;
  description: string;
  constraints: string | null;
  starter_code: string | null;
  order_index: number;
  test_cases: CandidateTestCaseItem[];
}

export interface AssessmentSessionResponse {
  attempt_id: string;
  assessment_id: string;
  title: string;
  description: string | null;
  language: string;
  difficulty: string;
  duration_minutes: number;
  mode: AssessmentMode;
  started_at: string;
  expires_at: string;
  time_remaining_seconds: number;
  status: string;
  score: number;
  total_points: number;
  completed_at: string | null;
  challenges: CandidateChallengeItem[];
}

export interface RunCodeRequest {
  language: string;
  source_code: string;
  custom_input?: string | null;
  entry_function?: string | null;
}

export interface TestCaseExecutionResult {
  test_case_id: string | null;
  input: string;
  expected_output: string | null;
  actual_output: string;
  passed: boolean;
  status: string;
  execution_time_ms: number;
  stderr: string | null;
  error_message: string | null;
}

export interface RunCodeResponse {
  challenge_id: string;
  language: string;
  status: string;
  total_cases: number;
  passed_cases: number;
  results: TestCaseExecutionResult[];
  overall_execution_time_ms: number;
}

export interface SubmissionCreate {
  submitted_code: string;
  language: string;
  entry_function?: string | null;
}

export interface CandidateTestCaseResultItem {
  test_case_id: string;
  status: string;
  points_awarded: number;
  is_hidden: boolean;
  execution_time_ms: number | null;
  input: string | null;
  expected_output: string | null;
  actual_output: string | null;
  error_message: string | null;
}

export interface SubmissionResponse {
  id: string;
  attempt_id: string;
  challenge_id: string;
  language: string;
  submitted_code: string;
  status: string;
  score: number;
  passed_test_cases: number;
  total_test_cases: number;
  submitted_at: string;
  test_case_results: CandidateTestCaseResultItem[];
}

export interface AssessmentFinishResponse {
  attempt_id: string;
  assessment_id: string;
  status: string;
  score: number;
  total_points: number;
  completed_at: string;
}

export interface DebugInteractionItem {
  id: string;
  request_index: number;
  candidate_message: string;
  ai_response: string | null;
  created_at: string;
}

export interface DebugSessionResponse {
  session_id: string;
  challenge_id: string;
  status: string;
  ai_requests_used: number;
  max_ai_requests: number;
  ai_requests_remaining: number;
  total_tokens_used: number;
  max_total_tokens: number;
  tokens_remaining: number;
  max_output_tokens: number;
  max_context_bytes: number;
  interactions: DebugInteractionItem[];
}

export interface DebugAskRequest {
  candidate_message: string;
  code_context: string;
  error_context?: string | null;
}

export interface DebugAskResponse {
  interaction_id: string;
  request_index: number;
  ai_response: string;
  tokens_billed: number;
  total_tokens_used: number;
  tokens_remaining: number;
  ai_requests_used: number;
  ai_requests_remaining: number;
  is_budget_exhausted: boolean;
}

export function listCandidateAssessments(): Promise<
  CandidateAssessmentListItem[]
> {
  return apiRequest<CandidateAssessmentListItem[]>("/candidate/assessments");
}

export function startOrResumeAssessment(
  assessmentId: string
): Promise<AssessmentSessionResponse> {
  return apiRequest<AssessmentSessionResponse>(
    `/candidate/assessments/${assessmentId}/start`,
    { method: "POST" }
  );
}

export function getAssessmentSession(
  assessmentId: string
): Promise<AssessmentSessionResponse> {
  return apiRequest<AssessmentSessionResponse>(
    `/candidate/assessments/${assessmentId}/session`
  );
}

export function runChallengeCode(
  assessmentId: string,
  challengeId: string,
  payload: RunCodeRequest
): Promise<RunCodeResponse> {
  return apiRequest<RunCodeResponse>(
    `/candidate/assessments/${assessmentId}/challenges/${challengeId}/run`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export function submitChallengeSolution(
  assessmentId: string,
  challengeId: string,
  payload: SubmissionCreate
): Promise<SubmissionResponse> {
  return apiRequest<SubmissionResponse>(
    `/candidate/assessments/${assessmentId}/challenges/${challengeId}/submit`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export function finishAssessment(
  assessmentId: string
): Promise<AssessmentFinishResponse> {
  return apiRequest<AssessmentFinishResponse>(
    `/candidate/assessments/${assessmentId}/finish`,
    { method: "POST" }
  );
}

export function startDebugSession(
  assessmentId: string,
  challengeId: string
): Promise<DebugSessionResponse> {
  return apiRequest<DebugSessionResponse>(
    `/candidate/assessments/${assessmentId}/challenges/${challengeId}/debug/start`,
    { method: "POST" }
  );
}

export function getDebugSession(
  assessmentId: string,
  challengeId: string
): Promise<DebugSessionResponse> {
  return apiRequest<DebugSessionResponse>(
    `/candidate/assessments/${assessmentId}/challenges/${challengeId}/debug`
  );
}

export function askDebugQuestion(
  assessmentId: string,
  challengeId: string,
  payload: DebugAskRequest,
  idempotencyKey?: string
): Promise<DebugAskResponse> {
  const headers: Record<string, string> = {};
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }
  return apiRequest<DebugAskResponse>(
    `/candidate/assessments/${assessmentId}/challenges/${challengeId}/debug/ask`,
    {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    }
  );
}
