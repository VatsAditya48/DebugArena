import {
  apiRequest,
  type Assessment,
  type AssessmentCreate,
  type AssessmentMode,
} from "./api";

export interface AssessmentUpdate {
  title?: string;
  description?: string | null;
  language?: string;
  difficulty?: "easy" | "medium" | "hard";
  duration_minutes?: number;
  question_count?: number;
  mode?: AssessmentMode;
}

export interface TestCaseCreate {
  input: string;
  expected_output: string;
  is_hidden: boolean;
  points: number;
}

export interface TestCase {
  id: string;
  input: string;
  expected_output: string;
  is_hidden: boolean;
  points: number;
  created_at: string;
}

export interface ChallengeCreate {
  assessment_id: string;
  title: string;
  description: string;
  constraints?: string | null;
  starter_code?: string | null;
  order_index: number;
  test_cases: TestCaseCreate[];
}

export interface ChallengeUpdate {
  title?: string;
  description?: string;
  constraints?: string | null;
  starter_code?: string | null;
  order_index?: number;
}

export interface Challenge {
  id: string;
  assessment_id: string;
  title: string;
  description: string;
  constraints: string | null;
  starter_code: string | null;
  order_index: number;
  test_cases: TestCase[];
  created_at: string;
  updated_at: string;
}

export interface RecruiterAttemptSummary {
  id: string;
  candidate_id: string;
  candidate_name: string;
  candidate_email: string;
  status: string;
  score: number;
  total_points: number;
  started_at: string;
  completed_at: string | null;
}

export interface RecruiterTestCaseResultItem {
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

export interface RecruiterSubmissionDetail {
  id: string;
  attempt_id: string;
  challenge_id: string;
  language: string;
  submitted_code: string;
  status: string;
  score: number;
  passed_test_cases: number;
  total_test_cases: number;
  runtime_ms: number | null;
  submitted_at: string;
  test_case_results: RecruiterTestCaseResultItem[];
}

export interface RecruiterAttemptDetail {
  id: string;
  assessment_id: string;
  candidate_id: string;
  candidate_name: string;
  candidate_email: string;
  status: string;
  score: number;
  total_points: number;
  started_at: string;
  completed_at: string | null;
  submissions: RecruiterSubmissionDetail[];
}

export interface RecruiterDebugInteractionItem {
  id: string;
  request_index: number;
  request_status: string;
  candidate_message: string;
  code_context: string;
  error_context: string | null;
  ai_response: string | null;
  raw_ai_response: string | null;
  model_id: string | null;
  prompt_version: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  duration_ms: number | null;
  leakage_detected: boolean;
  idempotency_key: string | null;
  created_at: string;
}

export interface RecruiterDebugSessionItem {
  session_id: string;
  challenge_id: string;
  challenge_title: string;
  status: string;
  ai_requests_used: number;
  total_tokens_used: number;
  interactions: RecruiterDebugInteractionItem[];
}

export function listAssessments(): Promise<Assessment[]> {
  return apiRequest<Assessment[]>("/assessments");
}

export function getAssessment(assessmentId: string): Promise<Assessment> {
  return apiRequest<Assessment>(`/assessments/${assessmentId}`);
}

export function createAssessment(
  payload: AssessmentCreate
): Promise<Assessment> {
  return apiRequest<Assessment>("/assessments", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateAssessment(
  assessmentId: string,
  payload: AssessmentUpdate
): Promise<Assessment> {
  return apiRequest<Assessment>(`/assessments/${assessmentId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteAssessment(assessmentId: string): Promise<void> {
  return apiRequest<void>(`/assessments/${assessmentId}`, {
    method: "DELETE",
  });
}

export function publishAssessment(assessmentId: string): Promise<Assessment> {
  return apiRequest<Assessment>(`/assessments/${assessmentId}/publish`, {
    method: "POST",
  });
}

export function listChallengesByAssessment(
  assessmentId: string
): Promise<Challenge[]> {
  return apiRequest<Challenge[]>(`/challenges/assessment/${assessmentId}`);
}

export function createChallenge(payload: ChallengeCreate): Promise<Challenge> {
  return apiRequest<Challenge>("/challenges", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateChallenge(
  challengeId: string,
  payload: ChallengeUpdate
): Promise<Challenge> {
  return apiRequest<Challenge>(`/challenges/${challengeId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteChallenge(challengeId: string): Promise<void> {
  return apiRequest<void>(`/challenges/${challengeId}`, {
    method: "DELETE",
  });
}

export function listAssessmentAttempts(
  assessmentId: string
): Promise<RecruiterAttemptSummary[]> {
  return apiRequest<RecruiterAttemptSummary[]>(
    `/assessments/${assessmentId}/attempts`
  );
}

export function getRecruiterAttemptDetail(
  assessmentId: string,
  attemptId: string
): Promise<RecruiterAttemptDetail> {
  return apiRequest<RecruiterAttemptDetail>(
    `/assessments/${assessmentId}/attempts/${attemptId}`
  );
}

export function getRecruiterAttemptDebugTelemetry(
  assessmentId: string,
  attemptId: string
): Promise<RecruiterDebugSessionItem[]> {
  return apiRequest<RecruiterDebugSessionItem[]>(
    `/assessments/${assessmentId}/attempts/${attemptId}/debug`
  );
}
