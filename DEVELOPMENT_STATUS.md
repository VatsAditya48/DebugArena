# DebugArena — Development Status

**Project:** AI-Powered Proctored Technical Assessment Platform  
**Target Deadline:** 10 December 2026  
**Active Branch:** `feature/backend-integration` (Branched from `e236ee8`)  
**Lead Role:** Senior Backend Engineer & Integration Engineer  
**Last Updated:** 23 November 2026  

---

## 1. Git & Environment Baseline

- **Current Branch:** `feature/backend-integration`
- **Base Commit:** `e236ee8fae7c5b752eaa5705438915c55be1d7bc`
- **Working Tree State:** All changes in working tree (zero unapproved commits, zero branch resets).
  - `backend/app/main.py`: Original comment preserved (`# This calls our custom logging function.`).
  - `backend/scripts/create_recruiter.py`: Retrieved and verified.
  - `frontend/.env.example`: Retrieved.
  - `frontend/src/services/health.ts`: Retrieved.
- **Backend Test Suite:** **140 passed, 1 skipped (total 141 test cases)**:
  - `test_assessments.py`: 18 passed
  - `test_challenges.py`: 16 passed
  - `test_auth.py`: 12 passed
  - `test_candidate_sessions.py`: 9 passed
  - `test_code_runner_engine.py`: 17 passed, 1 skipped (live Docker skip when daemon offline)
  - `test_evaluation_engine.py`: 16 passed
  - `test_execution_api.py`: 15 passed
  - `test_guided_debugging.py`: 28 passed
  - `test_e2e_integration.py`: 3 passed (complete lifecycle, RBAC isolation, JavaScript execution & submission)
  - `test_pg_concurrency.py`: 6 passed against PostgreSQL 18 (skipped in SQLite run when `PG_TEST_DATABASE_URL` unset)
- **PostgreSQL 18 Migration & Concurrency Verification:**
  - Real PostgreSQL 18 test cluster initialized and verified against Alembic migrations through `f5a9b1c2d3e4` (`alembic_version` confirmed).
  - All 6 PostgreSQL row-locking concurrency tests passing (two workers recovering same interaction, recovery racing with Phase 3 settlement, late Gemini response fenced out after reaping, late worker cannot clear newer in-flight lock, zero duplicate billing under high concurrency, remaining budget never negative).
- **Frontend Baseline:** Oxlint (0 errors, 0 warnings), TypeScript compile (`tsc -b`), & Vite build passing cleanly (`dist/` produced).
- **Docker Daemon Status:** Docker CLI v29.9.2 installed; daemon offline on current local machine. Live Docker container execution is cleanly skipped in unit tests and verified via mocked invocation flags, container timeout forced cleanup, and HTTP 503 unavailability handling.

---

## 2. Priority Tracking Matrix

### Priority P0: Core Backend & Data Persistence
| Task / Subsystem | Status | Files Involved | Notes |
|---|---|---|---|
| **P0.1: Authentication Tests** | **COMPLETED** | `backend/tests/test_auth.py` | 12 tests covering registration, login, `/me`, logout, session invalidation, and RBAC (`recruiter` vs `candidate`). |
| **P0.2: Challenge Deletion API** | **COMPLETED** | `backend/app/api/v1/endpoints/challenges.py`, `backend/app/services/challenge.py`, `backend/app/repositories/challenge.py`, `backend/tests/test_challenges.py` | `DELETE /challenges/{id}` added with recruiter authorization and draft assessment status checks. 3 tests added. |
| **P0.3: Candidate Assessment Session APIs** | **COMPLETED** | `backend/app/api/v1/endpoints/candidate_assessments.py`, `backend/app/services/candidate_assessment.py`, `backend/app/schemas/candidate_assessment.py` | Endpoints for candidates to start/resume sessions, view countdown timer, and load public test cases. |
| **P0.4: Assessment Attempt & Submission Models** | **COMPLETED** | `backend/app/models/assessment_attempt.py`, `backend/app/models/submission.py`, `backend/app/models/test_case_result.py`, `backend/app/models/__init__.py` | Database models with foreign keys, check constraints, cascade deletions, and back-populates on User and Assessment. |
| **P0.5: Alembic Migration for Submissions** | **COMPLETED** | `backend/alembic/versions/e4b892a01f5c_add_attempts_and_submissions.py` | Linear migration chaining from `1394c2d94b22` creating `assessment_attempts`, `submissions`, and `test_case_results`. |
| **P0.6: Candidate Submission Persistence API** | **COMPLETED** | `backend/app/api/v1/endpoints/candidate_assessments.py`, `backend/app/repositories/submission.py` | Endpoints to submit code per challenge (`POST .../challenges/{id}/submit`) and finalize assessment (`POST .../finish`). Recruiter attempts view (`GET /assessments/{id}/attempts`). 9 tests in `test_candidate_sessions.py`. |

### Priority P1: Execution, AI & Integration
| Task / Subsystem | Status | Files Involved | Notes |
|---|---|---|---|
| **P1.1: Isolated Code Runner Engine & Security Hardening** | **VERIFIED & HARDENED** | `code-runner/Dockerfile`, `code-runner/entrypoint.py`, `code-runner/runner.py`, `code-runner/README.md`, `backend/app/core/config.py`, `backend/app/schemas/execution.py`, `backend/app/services/code_runner.py`, `backend/app/api/v1/endpoints/execution.py`, `backend/tests/test_code_runner_engine.py`, `backend/tests/test_execution_api.py` | Mandatory Docker execution in production (`code_runner_backend = "docker"`). Silent fallback removed (`auto` prohibited). Controlled HTTP 503 on daemon unavailability. Subprocess runner strictly restricted to explicit test fixtures. Unique tracked container name (`debugarena-runner-<uuid>`) with forced `docker rm -f` cleanup on timeout/failure. Enforces `--security-opt no-new-privileges:true`, `--network none`, `--memory 512m`, `--memory-swap 512m`, `--cpus 1.0`, `--pids-limit 64`, `--read-only`, non-root user (1001:1001), and dropped caps. Output capped at 64KB. Hidden test cases strictly protected. 32 tests passing. |
| **P1.2: Test-Case Evaluation Engine** | **COMPLETED & VERIFIED** | `backend/app/services/evaluation.py`, `backend/app/services/candidate_assessment.py`, `backend/app/schemas/candidate_assessment.py`, `backend/tests/test_evaluation_engine.py` | Automated deterministic evaluation comparing candidate code against public & hidden test cases. Output normalization policy (CRLF/CR to LF, trailing whitespace per line stripped, leading/trailing empty lines stripped). Auto-detects function signatures for LeetCode-style starter code or standard CLI stdin/stdout. Strict hidden test case security (masks input, expected, actual, error). Full submission persistence: records `Submission` and `TestCaseResult` rows. Submission history preserved across repeated submissions. Best Score per Challenge aggregation policy (`AssessmentAttempt.score = sum(max(score per challenge))`). Bounded memory output streaming prevents host RAM exhaustion. Handled syntax errors early, timeouts, runtime errors, and 503 worker unavailable. 16 comprehensive tests in `test_evaluation_engine.py`. |
| **Guided AI Debugging (`guided_debugging` mode)** | **COMPLETED & HARDENED** | `backend/app/models/debug_challenge_config.py`, `backend/app/models/debug_session.py`, `backend/app/models/debug_ai_interaction.py`, `backend/app/models/assessment.py`, `backend/alembic/versions/f5a9b1c2d3e4_add_guided_debugging_tables.py`, `backend/app/core/config.py`, `backend/app/services/gemini_client.py`, `backend/app/services/solution_leakage_filter.py`, `backend/app/services/debug_assistant.py`, `backend/app/schemas/debug_session.py`, `backend/app/api/v1/endpoints/candidate_debug.py`, `backend/app/api/v1/endpoints/assessments.py`, `backend/tests/test_guided_debugging.py` | Interactive pedagogical AI debugging assistant powered by Gemini (`gemini-3.8-flash` configurable). Session lifecycle bound to candidate attempt with DB constraints `(attempt_id, challenge_id)`. Two-phase atomic token & request reservation with row locks (`with_for_update()`). Strict failure taxonomy: definite provider failures refund slots; upstream timeouts/drops billed conservatively with full outstanding reservation consumed to prevent candidate budget evasion. Full idempotency via DB unique index on `(session_id, idempotency_key)` with error reproduction (503, 504, 500). Stale-worker fencing via row locks (`interaction.request_status == 'pending'`) discards late responses after reaping (HTTP 504), preventing lock clearing of newer requests and preventing double-billing. Strictly idempotent recovery (`_recover_in_flight_session`). Four-tier solution leakage defense (entry signatures, patch directives, inline assignments, JS arrow functions, AST parsable functions & length, code-to-prose density). Decoupled from execution & evaluation: candidate budget exhaustion returns 429 for AI questions but never blocks `/run` or `/submit`. All independent security audit findings verified with 28 comprehensive tests in `test_guided_debugging.py`. |
| **P1.3: Gemini AI Evaluation Service** | Queued (Next Phase) | `backend/app/services/ai_evaluation.py` | Post-submission AI analysis for debugging methodology, code quality, and structured recruiter feedback. |
| **P1.4: Frontend-Backend Candidate Integration** | Pending | `frontend/src/services/api.ts`, `frontend/src/pages/CandidatePortal.tsx` | Wire real candidate session, run, guided debugging chat, and submission APIs to the candidate portal without modifying other UI components. |

### Priority P2: Verification, Hardening & Deployment
| Task / Subsystem | Status | Files Involved | Notes |
|---|---|---|---|
| **P2.1: End-to-End Integration Tests** | **COMPLETED & VERIFIED** | `backend/tests/test_e2e_integration.py` | Full candidate and recruiter lifecycle verification: assessment creation with mode (`standard` and `guided_debugging`), challenge creation with public/hidden test cases, assessment publishing, candidate registration & authentication, candidate session initialization & resume, guided AI debugging with token reservation & idempotency caching, candidate code execution (`/run`), candidate evaluation & submission (`/submit`) with hidden test protection, attempt finalization (`/finish`), recruiter attempt listing & detail inspection, and recruiter debugging telemetry review. RBAC boundaries and tenant isolation verified. Python and JavaScript execution verified. 3 tests passing. |
| **P2.2: Rate Limiting & Security Hardening** | Pending | `backend/app/core/security.py`, middleware | Request rate limiting, payload size limits, and sanitization. |
| **P2.3: Production Deployment Readiness** | Pending | `infrastructure/`, `Dockerfile` | Backend Docker containerization and compose orchestration. |

---

## 3. API Contracts (P1.1 Code Execution)

### Candidate Code Execution API (Public Test Cases / Custom Input)
- **Endpoint:** `POST /api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/run`
- **Headers:** `Authorization: Bearer <candidate_token>`
- **Request Body (Public Test Cases Run):**
  ```json
  {
    "language": "python",
    "source_code": "import sys\nlines = sys.stdin.read().split()\nprint(int(lines[0]) + int(lines[1]))",
    "custom_input": null
  }
  ```
- **Response (200 OK):**
  ```json
  {
    "challenge_id": "8f3e2b1a-...",
    "language": "python",
    "status": "passed",
    "total_cases": 2,
    "passed_cases": 2,
    "results": [
      {
        "test_case_id": "3c4d5e6f-...",
        "input": "5\n10",
        "expected_output": "15",
        "actual_output": "15\n",
        "passed": true,
        "status": "passed",
        "execution_time_ms": 48,
        "stderr": null,
        "error_message": null
      }
    ],
    "overall_execution_time_ms": 90
  }
  ```
- **Security Protections:**
  - `401 Unauthorized`: Missing, expired, or revoked Bearer token.
  - `403 Forbidden`: Non-candidate role (e.g. recruiter), or assessment attempt completed/expired.
  - `404 Not Found`: Attempt not found or challenge ID does not belong to the assessment.
  - `422 Unprocessable Content`: Language not supported, blank source code, source code > 64KB, or stdin > 32KB.
  - `503 Service Unavailable`: Docker daemon unavailable (safe, controlled error with zero host fallback).

---

## 4. API Contracts (P1.2 Candidate Submission & Evaluation)

### Candidate Submit Challenge Endpoint
- **Endpoint:** `POST /api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/submit`
- **Headers:** `Authorization: Bearer <candidate_token>`
- **Request Body:**
  ```json
  {
    "language": "python",
    "source_code": "def solution(x):\n    return x * 2",
    "entry_function": "solution"
  }
  ```
- **Candidate-Facing Response (200 OK):**
  ```json
  {
    "submission_id": "9a1b2c3d-...",
    "challenge_id": "8f3e2b1a-...",
    "language": "python",
    "status": "passed",
    "score": 100.0,
    "max_score": 100.0,
    "passed_cases": 2,
    "total_cases": 2,
    "created_at": "2026-11-22T18:25:00Z",
    "test_case_results": [
      {
        "test_case_id": "3c4d5e6f-...",
        "is_hidden": false,
        "input": "5",
        "expected_output": "10",
        "actual_output": "10",
        "passed": true,
        "execution_time_ms": 42,
        "status": "passed",
        "points_awarded": 50.0,
        "error_message": null
      }
    ]
  }
  ```

### Hidden Test Case Protection Rules
- Backend evaluates candidate code against all test cases (both public and hidden) in isolated execution.
- All individual test run results (actual output, execution time, error status, points) are permanently recorded in `test_case_results` in the database.
- **Candidate-Facing Responses:** Candidate responses **only** include public test cases in `test_case_results`. Hidden test cases are completely excluded from per-test results, ensuring candidates cannot infer pass/fail, points awarded, inputs, expected outputs, actual outputs, or error traces for individual hidden tests.
- **Recruiter-Facing Access:** Authorized recruiters can inspect full attempt details and complete submission data (including all hidden test inputs, outputs, error traces, and points) via `GET /api/v1/assessments/{assessment_id}/attempts/{attempt_id}`. Candidates attempting to access recruiter endpoints receive HTTP 403 Forbidden.

### Scoring, Normalization & Concurrency Policies
1. **Normalization Policy:**
   - CRLF and CR are normalized to LF (`\n`).
   - Leading and trailing empty lines are stripped from overall output.
   - Non-empty lines strictly preserve all internal, leading, and trailing whitespace (e.g. indentation, columnar alignment, ASCII art).
2. **Repeated Submissions:**
   - Every submission is stored as an immutable audit record in the `submissions` table.
   - History is never overwritten.
3. **Assessment Attempt Best-Score Policy & Concurrency Safety:**
   - When calculating the overall attempt score (`AssessmentAttempt.score`), DebugArena uses the Best Score per Challenge policy:
     $$\text{Attempt.score} = \sum_{c \in \text{Challenges}} \max_{s \in \text{Submissions}(c)} s.\text{score}$$
   - **Transaction Safety & Monotonicity:** Attempt updates acquire a row-level lock (`with_for_update()`) and apply a monotonic guard (`attempt.score = max(attempt.score, new_total_score)`). Lower-scoring concurrent submissions can never overwrite or reduce a candidate's earned score.

---

## 5. API Contracts & Architecture (Guided AI Debugging)

### Candidate Start / Resume Debug Session
- **Endpoint:** `POST /api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/debug/start`
- **Headers:** `Authorization: Bearer <candidate_token>`
- **Response (200 OK):**
  ```json
  {
    "session_id": "e6a7b8c9-...",
    "attempt_id": "a1b2c3d4-...",
    "challenge_id": "c5d6e7f8-...",
    "status": "active",
    "bug_category": "boundary_condition",
    "ai_requests_used": 1,
    "max_ai_requests": 10,
    "total_tokens_used": 350,
    "max_total_tokens": 2500,
    "max_context_bytes": 8192,
    "interactions": [
      {
        "id": "f1e2d3c4-...",
        "request_index": 1,
        "candidate_message": "Why does my loop not terminate?",
        "ai_response": "Examine how mid is calculated and updated when target is not found.",
        "request_status": "completed",
        "created_at": "2026-11-23T12:00:00Z"
      }
    ]
  }
  ```

### Candidate Ask Debug Assistant
- **Endpoint:** `POST /api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/debug/ask`
- **Headers:**
  - `Authorization: Bearer <candidate_token>`
  - `Idempotency-Key: <unique-uuid-or-string>` (Optional but recommended)
- **Request Body:**
  ```json
  {
    "candidate_message": "Can you give me a hint on why binary search loops infinitely?",
    "code_context": "def binary_search(arr, target):\n    low, high = 0, len(arr) - 1\n..."
  }
  ```
- **Response (200 OK):**
  ```json
  {
    "interaction_id": "f1e2d3c4-...",
    "session_id": "e6a7b8c9-...",
    "request_index": 2,
    "ai_response": "Look at the branches where `arr[mid] < target` and `arr[mid] > target`. If `low` or `high` is assigned `mid` directly without an offset, the search window will never shrink when `high - low == 1`.",
    "requests_remaining": 8,
    "tokens_remaining": 2150,
    "created_at": "2026-11-23T12:05:00Z"
  }
  ```

### Candidate Read Debug Session
- **Endpoint:** `GET /api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/debug`
- **Headers:** `Authorization: Bearer <candidate_token>`
- **Response:** Current session details and interaction history. Returns HTTP 404 if no debug session has been started yet.

### Recruiter Debug Telemetry
- **Endpoint:** `GET /api/v1/assessments/{assessment_id}/attempts/{attempt_id}/debug`
- **Headers:** `Authorization: Bearer <recruiter_token>`
- **Response (200 OK):**
  ```json
  [
    {
      "session_id": "e6a7b8c9-...",
      "challenge_id": "c5d6e7f8-...",
      "challenge_title": "Fix Binary Search Bug",
      "bug_category": "boundary_condition",
      "bug_description": "Line 8 has low = mid instead of low = mid + 1.",
      "status": "active",
      "ai_requests_used": 2,
      "max_ai_requests": 10,
      "total_tokens_used": 680,
      "max_total_tokens": 2500,
      "interactions": [
        {
          "id": "f1e2d3c4-...",
          "request_index": 1,
          "candidate_message": "...",
          "code_context": "...",
          "ai_response": "...",
          "raw_ai_response": "...",
          "prompt_tokens": 240,
          "completion_tokens": 85,
          "total_tokens": 325,
          "request_status": "completed",
          "leakage_detected": false,
          "created_at": "2026-11-23T12:00:00Z"
        }
      ]
    }
  ]
  ```

### Guided Debugging Guardrails & Security Architecture
1. **Mode Enforcement & Relational Integrity:**
   - Guided AI Debugging endpoints reject standard assessments (`Assessment.mode == 'standard'`) with HTTP 400 Bad Request.
   - Challenge membership within the assessment, active non-expired attempt status, and candidate ownership are strictly validated before starting or interacting with a debug session.
2. **Two-Phase Atomic Reservation & Settlement:**
   - Uses PostgreSQL/SQLAlchemy row-level locking (`with_for_update()`) on `debug_sessions`.
   - Phase 1: Pre-counts prompt tokens via Gemini API (`countTokens`). Reserves prompt tokens + `max_output_tokens` against budget and sets `in_flight_requests = 1`. If remaining budget is insufficient, returns HTTP 429 without calling generation. If another request is currently in-flight on the same session, returns HTTP 409 Conflict.
   - Phase 2: Post-flight settlement updates `total_tokens_used` with actual Gemini `usageMetadata`, releases reservation, and resets `in_flight_requests = 0`.
3. **Provider Failure Accounting:**
   - **Definite Errors (`GeminiDefiniteError`):** When provider explicitly rejects the request (e.g. 400, 401, 403, 429 quota exhaustion), generation definitely did not take place. The request slot is refunded (`ai_requests_used -= 1`), reservations released, and a clean HTTP 503 returned.
   - **Upstream Timeouts / Connection Drops (`GeminiTimeoutError`):** When timeout occurs or connection drops, upstream execution state is uncertain. To prevent retry storms and token exhaustion, request slots are NOT refunded. Estimated prompt tokens are conservatively committed into `total_tokens_used`, the interaction is marked `upstream_timeout`, and an HTTP 504 Gateway Timeout is returned.
4. **Idempotency Guarantee:**
   - Supported via `Idempotency-Key` header and backed by a database unique index `(session_id, idempotency_key)` allowing multiple NULLs.
   - A `pending` interaction row is committed before invoking Gemini.
   - Repeated requests with the same key while the original is pending return HTTP 409 Conflict. Once settled, the cached interaction response is returned immediately without re-invoking Gemini or billing extra tokens.
5. **Layered Solution Leakage Defense (`SolutionLeakageFilter`):**
   - **Layer 1 (Entry Function Declarations):** Detects `def <entry_function>(...)` or `function <entry_function>(...)`.
   - **Layer 2 (Direct Replacement Directives):** Catches directives like "replace line 5 with", "change to", "fix by writing".
   - **Layer 3 (AST Parser & Code Block Length):** Parses code blocks with Python AST. Flags any block containing complete function definitions or code lines $\ge 4$.
   - **Layer 4 (Code-to-Prose Density):** Rejects responses where code characters comprise $> 45\%$ of total characters.
   - Leaked code is intercepted and replaced with safe pedagogical guidance: *"I cannot provide the code solution or direct code replacement. Instead, consider this hint: check the loop boundary condition..."*. The interaction is marked `leakage_detected = true`.
6. **Data Privacy & Recruiter Separation:**
   - `raw_ai_response`, token consumption breakdowns, and unredacted debugging transcripts are restricted to recruiter endpoints (`GET /assessments/{id}/attempts/{attempt_id}/debug`). Candidates only receive sanitized pedagogical hints.
7. **Execution & Evaluation Decoupling:**
   - Exhausting AI debugging requests or token budgets never impairs candidate code testing (`/run`) or final submission (`/submit`). Correctness is always determined strictly by the deterministic Docker evaluation engine.
