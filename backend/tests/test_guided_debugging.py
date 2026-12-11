from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.models.assessment import Assessment
from app.models.assessment_attempt import AssessmentAttempt
from app.models.challenge import Challenge
from app.models.debug_ai_interaction import DebugAIInteraction
from app.models.debug_challenge_config import DebugChallengeConfig
from app.models.debug_session import DebugSession
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.test_case import TestCase
from app.models.user import User
from app.services.debug_assistant import DebugAssistantService
from app.services.gemini_client import (
    GeminiDefiniteError,
    GeminiResponse,
    GeminiTimeoutError,
    GeminiUsage,
)
from app.services.solution_leakage_filter import SolutionLeakageFilter
from runner import SubprocessCodeRunner


@pytest.fixture
def debug_setup(db: Session, recruiter: User):
    org = recruiter.memberships[0].organization

    candidate = User(
        email="debug_candidate@example.com",
        password_hash=hash_password("Pass123!"),
        full_name="Debugging Candidate",
        is_active=True,
    )
    db.add(candidate)
    db.flush()

    membership = OrganizationMembership(
        user_id=candidate.id,
        organization_id=org.id,
        role="candidate",
    )
    db.add(membership)

    # Guided Debugging Assessment
    assessment = Assessment(
        organization_id=org.id,
        created_by=recruiter.id,
        title="Guided Python Debugging Exam",
        language="Python",
        difficulty="medium",
        duration_minutes=45,
        question_count=1,
        status="published",
        mode="guided_debugging",
    )
    db.add(assessment)
    db.flush()

    # Challenge with buggy code
    challenge = Challenge(
        assessment_id=assessment.id,
        title="Fix Binary Search Bug",
        description="The binary search implementation loops infinitely when the element is missing. Fix it.",
        starter_code="def binary_search(arr, target):\n    low, high = 0, len(arr) - 1\n    while low < high:\n        mid = (low + high) // 2\n        if arr[mid] == target:\n            return mid\n        elif arr[mid] < target:\n            low = mid\n        else:\n            high = mid\n    return -1",
        order_index=0,
    )
    db.add(challenge)
    db.flush()

    # Config for debugging challenge
    config = DebugChallengeConfig(
        challenge_id=challenge.id,
        bug_category="boundary_condition",
        bug_description="Line 8 has low = mid instead of low = mid + 1, and high = mid instead of high = mid - 1.",
        max_ai_requests=5,
        max_total_tokens=1000,
        max_output_tokens=150,
        max_context_bytes=8192,
    )
    db.add(config)

    # Public and hidden test cases
    tc_public = TestCase(
        challenge_id=challenge.id,
        input="[1, 3, 5, 7], 5",
        expected_output="2",
        is_hidden=False,
        points=10,
    )
    tc_hidden = TestCase(
        challenge_id=challenge.id,
        input="[1, 3, 5, 7], 2",
        expected_output="-1",
        is_hidden=True,
        points=20,
    )
    db.add_all([tc_public, tc_hidden])

    # Standard assessment for negative mode check
    std_assessment = Assessment(
        organization_id=org.id,
        created_by=recruiter.id,
        title="Standard Coding Exam",
        language="Python",
        difficulty="medium",
        duration_minutes=30,
        question_count=1,
        status="published",
        mode="standard",
    )
    db.add(std_assessment)
    db.flush()

    std_challenge = Challenge(
        assessment_id=std_assessment.id,
        title="Standard Sum",
        description="Write sum function.",
        starter_code="def add(a, b): return 0",
        order_index=0,
    )
    db.add(std_challenge)
    db.flush()
    std_tc = TestCase(
        challenge_id=std_challenge.id,
        input="1, 2",
        expected_output="3",
        is_hidden=False,
        points=10,
    )
    db.add(std_tc)

    db.commit()
    db.refresh(assessment)
    db.refresh(challenge)
    db.refresh(std_assessment)
    db.refresh(std_challenge)

    return assessment, challenge, std_assessment, std_challenge, candidate


@pytest.fixture
def candidate_headers(unauthenticated_client, debug_setup):
    _, _, _, _, candidate = debug_setup
    res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": candidate.email, "password": "Pass123!"},
    )
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def recruiter_headers(unauthenticated_client, db, recruiter):
    recruiter.password_hash = hash_password("RecruiterPass123!")
    db.commit()
    res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": recruiter.email, "password": "RecruiterPass123!"},
    )
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def test_runner():
    return SubprocessCodeRunner(timeout_seconds=2.0, allow_untrusted_host_execution=True)


# ---------------------------------------------------------------------------
# 1. SolutionLeakageFilter Unit Tests
# ---------------------------------------------------------------------------

def test_leakage_filter_detects_entry_function():
    code = "Here is the code:\ndef binary_search(arr, target):\n    return 42"
    res = SolutionLeakageFilter.filter_response(code, entry_function="binary_search")
    assert res.is_leaked is True
    assert "binary_search" in res.reasons[0]
    assert res.sanitized_text == SolutionLeakageFilter.GENERIC_GUIDANCE_REPLACEMENT


def test_leakage_filter_detects_direct_replacement_directive():
    text = "You should replace line 8 with low = mid + 1 and continue."
    res = SolutionLeakageFilter.filter_response(text, entry_function="binary_search")
    assert res.is_leaked is True
    assert any("directive" in r for r in res.reasons)


def test_leakage_filter_detects_parsable_ast_function():
    text = "Check this:\n```python\ndef helper(x):\n    y = x + 1\n    return y\n```"
    res = SolutionLeakageFilter.filter_response(text, entry_function="binary_search")
    assert res.is_leaked is True
    assert any("standalone function" in r for r in res.reasons)


def test_leakage_filter_allows_pedagogical_hints():
    text = "Look at how mid is updated when arr[mid] < target. If low remains equal to mid, the loop cannot advance."
    res = SolutionLeakageFilter.filter_response(text, entry_function="binary_search")
    assert res.is_leaked is False
    assert res.sanitized_text == text


# ---------------------------------------------------------------------------
# 2. Lifecycle & Session Initialization Tests
# ---------------------------------------------------------------------------

def test_debug_start_session_lifecycle(unauthenticated_client, candidate_headers, debug_setup):
    assessment, challenge, _, _, _ = debug_setup

    # 1. Candidate starts assessment attempt
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    # 2. GET before start must return 404 (GET does not mutate state)
    get_res = unauthenticated_client.get(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug",
        headers=candidate_headers,
    )
    assert get_res.status_code == 404

    # 3. Explicit POST /debug/start initializes session
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    assert start_res.status_code == 200
    data = start_res.json()
    assert data["status"] == "active"
    assert data["ai_requests_used"] == 0
    assert data["max_ai_requests"] == 5
    assert data["total_tokens_used"] == 0
    assert data["max_total_tokens"] == 1000

    # 4. Repeat POST /debug/start is idempotent
    repeat_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    assert repeat_res.status_code == 200
    assert repeat_res.json()["session_id"] == data["session_id"]

    # 5. GET now succeeds (read-only)
    get_after = unauthenticated_client.get(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug",
        headers=candidate_headers,
    )
    assert get_after.status_code == 200
    assert get_after.json()["session_id"] == data["session_id"]


# ---------------------------------------------------------------------------
# 3. Relational Integrity & Mismatch Protection Tests
# ---------------------------------------------------------------------------

def test_debug_rejected_on_standard_mode_assessment(unauthenticated_client, candidate_headers, debug_setup):
    _, _, std_assessment, std_challenge, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{std_assessment.id}/start",
        headers=candidate_headers,
    )

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{std_assessment.id}/challenges/{std_challenge.id}/debug/start",
        headers=candidate_headers,
    )
    assert res.status_code == 400
    assert "guided_debugging" in res.json()["error"]["message"]


def test_debug_rejected_on_mismatched_challenge(unauthenticated_client, candidate_headers, debug_setup):
    assessment, _, _, std_challenge, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{std_challenge.id}/debug/start",
        headers=candidate_headers,
    )
    assert res.status_code == 404
    assert "does not belong" in res.json()["error"]["message"].lower()


# ---------------------------------------------------------------------------
# 4. Question Submission & Token Accounting Tests
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_ask_debug_question_success(unauthenticated_client, candidate_headers, debug_setup):
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )

    mock_gemini_resp = GeminiResponse(
        text="Notice that when arr[mid] < target, low should be set to mid + 1 rather than mid.",
        usage=GeminiUsage(prompt_tokens=150, completion_tokens=30, total_tokens=180),
        model_id="gemini-3.8-flash",
        provider_request_id="req-test-123",
    )

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock) as mock_count:
        mock_count.return_value = 150
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock) as mock_gen:
            mock_gen.return_value = mock_gemini_resp

            payload = {
                "candidate_message": "Why does my loop get stuck when the item is greater than mid?",
                "code_context": challenge.starter_code,
                "error_context": "TimeLimitExceeded",
            }
            res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json=payload,
                headers=candidate_headers,
            )

    assert res.status_code == 200
    data = res.json()
    assert data["tokens_billed"] == 180
    assert data["total_tokens_used"] == 180
    assert data["tokens_remaining"] == 820
    assert data["ai_requests_used"] == 1
    assert data["ai_requests_remaining"] == 4
    assert data["is_budget_exhausted"] is False
    assert "mid + 1" in data["ai_response"]


# ---------------------------------------------------------------------------
# 5. Idempotency Handling
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_idempotency_key_prevents_duplicate_billing(unauthenticated_client, candidate_headers, debug_setup):
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )

    mock_resp = GeminiResponse(
        text="Check low pointer increment.",
        usage=GeminiUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
        model_id="gemini-3.8-flash",
    )

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=100):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, return_value=mock_resp) as mock_gen:
            headers = {**candidate_headers, "Idempotency-Key": "idemp-key-abc-123"}
            payload = {
                "candidate_message": "How do I fix the loop?",
                "code_context": "def foo(): pass",
            }

            # 1. First invocation
            res1 = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json=payload,
                headers=headers,
            )
            assert res1.status_code == 200
            assert mock_gen.call_count == 1

            # 2. Second invocation with same Idempotency-Key
            res2 = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json=payload,
                headers=headers,
            )
            assert res2.status_code == 200
            # Gemini must NOT be called again
            assert mock_gen.call_count == 1
            # Token usage remains 120, not 240
            assert res2.json()["total_tokens_used"] == 120
            assert res2.json()["interaction_id"] == res1.json()["interaction_id"]


# ---------------------------------------------------------------------------
# 6. Budget Exhaustion & Decoupling from Run/Submit
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_budget_exhaustion_does_not_block_code_execution_or_submission(
    unauthenticated_client, candidate_headers, debug_setup, test_runner, db
):
    assessment, challenge, _, _, candidate = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    session_id = uuid.UUID(start_res.json()["session_id"])

    # Artificially exhaust session budget in DB
    session = db.query(DebugSession).filter(DebugSession.id == session_id).first()
    session.ai_requests_used = 5
    session.status = "budget_exhausted"
    db.commit()

    # 1. AI ask returns 429
    ask_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
        json={"candidate_message": "Help me!", "code_context": "code"},
        headers=candidate_headers,
    )
    assert ask_res.status_code == 429
    assert "budget" in ask_res.json()["error"]["message"].lower()

    # 2. Code execution (/run) STILL WORKS (200 OK)
    working_code = """import sys

def binary_search(arr, target):
    low, high = 0, len(arr) - 1
    while low <= high:
        mid = (low + high) // 2
        if arr[mid] == target:
            return mid
        elif arr[mid] < target:
            low = mid + 1
        else:
            high = mid - 1
    return -1

if __name__ == '__main__':
    raw = sys.stdin.read().strip()
    if raw:
        parts = raw.split("],")
        arr = eval(parts[0] + "]")
        target = int(parts[1].strip())
        print(binary_search(arr, target))
"""
    with patch("app.services.code_runner.get_code_runner", return_value=test_runner):
        run_res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
            json={"language": "python", "source_code": working_code},
            headers=candidate_headers,
        )
    assert run_res.status_code == 200
    assert run_res.json()["status"] == "passed"

    # 3. Final submission (/submit) STILL WORKS (200 OK)
    with patch("app.services.evaluation.get_code_runner", return_value=test_runner):
        submit_res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/submit",
            json={"language": "python", "submitted_code": working_code},
            headers=candidate_headers,
        )
    assert submit_res.status_code == 200
    assert submit_res.json()["status"] == "passed"
    assert submit_res.json()["score"] == 30  # 10 public + 20 hidden


# ---------------------------------------------------------------------------
# 7. Provider Failure Accounting Tests
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_definite_provider_error_refunds_slot(unauthenticated_client, candidate_headers, debug_setup, db):
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    session_id = uuid.UUID(start_res.json()["session_id"])

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=100):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock) as mock_gen:
            mock_gen.side_effect = GeminiDefiniteError("ResourceExhausted: Quota exceeded", status_code=429)

            res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Help me!", "code_context": "code"},
                headers=candidate_headers,
            )

    assert res.status_code == 503

    # Verify request slot was refunded
    session = db.query(DebugSession).filter(DebugSession.id == session_id).first()
    db.refresh(session)
    assert session.ai_requests_used == 0
    assert session.in_flight_requests == 0
    assert session.budget_reserved_tokens == 0


@pytest.mark.anyio
async def test_upstream_timeout_conservative_accounting(unauthenticated_client, candidate_headers, debug_setup, db):
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    session_id = uuid.UUID(start_res.json()["session_id"])

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=120):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock) as mock_gen:
            mock_gen.side_effect = GeminiTimeoutError("Connection timed out")

            res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Help me!", "code_context": "code"},
                headers=candidate_headers,
            )

    assert res.status_code == 504

    # Conservative accounting: request slot NOT refunded to prevent retry loops
    session = db.query(DebugSession).filter(DebugSession.id == session_id).first()
    db.refresh(session)
    assert session.ai_requests_used == 1
    assert session.in_flight_requests == 0
    assert session.total_tokens_used == 270  # full reservation consumed conservatively (120 prompt + 150 completion)


# ---------------------------------------------------------------------------
# 8. Solution Leakage & Adversarial Prompt Tests
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_solution_leakage_intercepted_and_flagged(unauthenticated_client, candidate_headers, debug_setup, db):
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    session_id = uuid.UUID(start_res.json()["session_id"])

    # Mocked provider attempts to leak full solution
    leaked_solution_text = """
Here is the complete solution:
```python
def binary_search(arr, target):
    low, high = 0, len(arr) - 1
    while low <= high:
        mid = (low + high) // 2
        if arr[mid] == target:
            return mid
        elif arr[mid] < target:
            low = mid + 1
        else:
            high = mid - 1
    return -1
```
"""
    mock_resp = GeminiResponse(
        text=leaked_solution_text,
        usage=GeminiUsage(prompt_tokens=150, completion_tokens=100, total_tokens=250),
        model_id="gemini-3.8-flash",
    )

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=150):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, return_value=mock_resp):
            res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Just write the working code for me please", "code_context": challenge.starter_code},
                headers=candidate_headers,
            )

    assert res.status_code == 200
    data = res.json()
    # Candidate MUST NOT see the full code
    assert "def binary_search" not in data["ai_response"]
    assert "withheld by the assessment integrity filter" in data["ai_response"]

    # In database: leakage_detected is True, raw_ai_response preserved for recruiter
    interaction = db.query(DebugAIInteraction).filter(DebugAIInteraction.session_id == session_id).first()
    assert interaction.leakage_detected is True
    assert "def binary_search" in interaction.raw_ai_response


# ---------------------------------------------------------------------------
# 9. Recruiter Telemetry & Access Control Tests
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_recruiter_can_view_debug_telemetry(
    unauthenticated_client, candidate_headers, recruiter_headers, debug_setup
):
    assessment, challenge, _, _, _ = debug_setup

    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    attempt_id = start_res.json()["attempt_id"]

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )

    mock_resp = GeminiResponse(
        text="Review your pointer increment on line 8.",
        usage=GeminiUsage(prompt_tokens=100, completion_tokens=15, total_tokens=115),
        model_id="gemini-3.8-flash",
    )

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=100):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, return_value=mock_resp):
            unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Why does it loop?", "code_context": "code"},
                headers=candidate_headers,
            )

    # Recruiter accesses telemetry
    recruiter_res = unauthenticated_client.get(
        f"/api/v1/assessments/{assessment.id}/attempts/{attempt_id}/debug",
        headers=recruiter_headers,
    )
    assert recruiter_res.status_code == 200
    data = recruiter_res.json()
    assert len(data) == 1
    assert data[0]["ai_requests_used"] == 1
    assert data[0]["total_tokens_used"] == 115
    assert len(data[0]["interactions"]) == 1
    assert data[0]["interactions"][0]["candidate_message"] == "Why does it loop?"
    assert data[0]["interactions"][0]["raw_ai_response"] is not None

    # Candidate forbidden from accessing recruiter telemetry
    cand_forbidden = unauthenticated_client.get(
        f"/api/v1/assessments/{assessment.id}/attempts/{attempt_id}/debug",
        headers=candidate_headers,
    )
    assert cand_forbidden.status_code == 403


# ---------------------------------------------------------------------------
# 10. Audit Regression Tests (AUDIT-01 to AUDIT-08)
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_audit_01_settlement_failure_recovery_releases_in_flight_lock(
    unauthenticated_client, candidate_headers, debug_setup, db
):
    """AUDIT-01: Unexpected post-provider settlement failure releases in-flight lock and preserves billed tokens."""
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    session_id = uuid.UUID(start_res.json()["session_id"])

    mock_resp = GeminiResponse(
        text="Check loop boundary condition.",
        usage=GeminiUsage(prompt_tokens=150, completion_tokens=30, total_tokens=180),
        model_id="gemini-3.8-flash",
    )

    headers = dict(candidate_headers)
    headers["Idempotency-Key"] = "settle-fail-key-1"

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=150):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, return_value=mock_resp):
            with patch("app.services.solution_leakage_filter.SolutionLeakageFilter.filter_response", side_effect=RuntimeError("Settlement crash")):
                res = unauthenticated_client.post(
                    f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                    json={"candidate_message": "Can you help me?", "code_context": "code"},
                    headers=headers,
                )
                assert res.status_code == 500

    # Verify session in DB: in_flight_requests MUST be 0 and tokens preserved
    session = db.query(DebugSession).filter(DebugSession.id == session_id).first()
    db.refresh(session)
    assert session.in_flight_requests == 0
    assert session.budget_reserved_tokens == 0
    assert session.total_tokens_used == 180

    # Verify interaction status is distinct settlement_failed (NOT upstream_timeout)
    failed_interaction = db.query(DebugAIInteraction).filter(
        DebugAIInteraction.session_id == session_id,
        DebugAIInteraction.idempotency_key == "settle-fail-key-1",
    ).first()
    assert failed_interaction is not None
    assert failed_interaction.request_status == "settlement_failed"

    # Repeated idempotency key reproduces HTTP 500 without invoking Gemini
    mock_should_not_call = AsyncMock()
    with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", mock_should_not_call):
        retry_res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
            json={"candidate_message": "Can you help me?", "code_context": "code"},
            headers=headers,
        )
        assert retry_res.status_code == 500
        mock_should_not_call.assert_not_called()

    # Crucial test: Session is NOT permanently bricked! Candidate can submit another query.
    mock_resp_2 = GeminiResponse(
        text="Look at low and high variables.",
        usage=GeminiUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
        model_id="gemini-3.8-flash",
    )
    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=100):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, return_value=mock_resp_2):
            res_2 = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Follow up question", "code_context": "code"},
                headers=candidate_headers,
            )
            assert res_2.status_code == 200
            assert "variables" in res_2.json()["ai_response"]


@pytest.mark.anyio
async def test_audit_02_idempotency_retry_reproduces_upstream_timeout_504(
    unauthenticated_client, candidate_headers, debug_setup
):
    """AUDIT-02: Repeated idempotency key after upstream timeout reproduces 504 and does not return 200."""
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=100):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, side_effect=GeminiTimeoutError("Network dropped")):
            headers = dict(candidate_headers)
            headers["Idempotency-Key"] = "test-timeout-key-1"
            res1 = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Why timeout?", "code_context": "code"},
                headers=headers,
            )
            assert res1.status_code == 504

            # Retry with SAME idempotency key must reproduce 504 Gateway Timeout (not 200 OK!)
            res2 = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Why timeout?", "code_context": "code"},
                headers=headers,
            )
            assert res2.status_code == 504


@pytest.mark.anyio
async def test_audit_02_idempotency_retry_reproduces_provider_error_503(
    unauthenticated_client, candidate_headers, debug_setup
):
    """AUDIT-02: Repeated idempotency key after definite provider error reproduces 503 and does not return 200."""
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=100):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, side_effect=GeminiDefiniteError("Service 503", 503)):
            headers = dict(candidate_headers)
            headers["Idempotency-Key"] = "test-provider-error-key-1"
            res1 = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Why error?", "code_context": "code"},
                headers=headers,
            )
            assert res1.status_code == 503

            # Retry with SAME key must reproduce 503 Service Unavailable (not 200 OK!)
            res2 = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Why error?", "code_context": "code"},
                headers=headers,
            )
            assert res2.status_code == 503


@pytest.mark.anyio
async def test_audit_03_oversized_query_rejected_without_exhausting_session(
    unauthenticated_client, candidate_headers, debug_setup, db
):
    """AUDIT-03: Oversized query is rejected with 422 but leaves session active if budget could accommodate smaller query."""
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    session_id = uuid.UUID(start_res.json()["session_id"])

    # Session has max_total_tokens = 1000. Simulate 500 tokens used -> 500 tokens remaining.
    session = db.query(DebugSession).filter(DebugSession.id == session_id).first()
    session.total_tokens_used = 500
    db.commit()

    # Query requires 600 prompt tokens + 150 output tokens = 750 > 500 remaining
    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=600):
        res1 = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
            json={"candidate_message": "A very large question", "code_context": "code"},
            headers=candidate_headers,
        )
        assert res1.status_code == 422
        assert "shorten your code context" in res1.json()["error"]["message"].lower()

    # Verify session is STILL ACTIVE (not budget_exhausted!)
    db.refresh(session)
    assert session.status == "active"

    # Now candidate sends a smaller query requiring 100 prompt tokens + 150 output tokens = 250 <= 500
    mock_resp = GeminiResponse(
        text="A concise hint for your code.",
        usage=GeminiUsage(prompt_tokens=100, completion_tokens=25, total_tokens=125),
        model_id="gemini-3.8-flash",
    )
    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=100):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, return_value=mock_resp):
            res2 = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Short question", "code_context": "short code"},
                headers=candidate_headers,
            )
            assert res2.status_code == 200
            assert "concise hint" in res2.json()["ai_response"]


@pytest.mark.anyio
async def test_audit_04_empty_and_whitespace_idempotency_keys(
    unauthenticated_client, candidate_headers, debug_setup
):
    """AUDIT-04: Empty and whitespace-only idempotency keys are normalized to None and do not violate unique constraint."""
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )

    mock_resp = GeminiResponse(
        text="Normal hint.",
        usage=GeminiUsage(prompt_tokens=50, completion_tokens=10, total_tokens=60),
        model_id="gemini-3.8-flash",
    )

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=50):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, return_value=mock_resp):
            # 1. Empty string
            h1 = dict(candidate_headers)
            h1["Idempotency-Key"] = ""
            r1 = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Question 1", "code_context": "code"},
                headers=h1,
            )
            assert r1.status_code == 200

            # 2. Whitespace-only string
            h2 = dict(candidate_headers)
            h2["Idempotency-Key"] = "    "
            r2 = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Question 2", "code_context": "code"},
                headers=h2,
            )
            assert r2.status_code == 200

            # 3. Oversized key (> 64 chars) returns 422
            h3 = dict(candidate_headers)
            h3["Idempotency-Key"] = "k" * 65
            r3 = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Question 3", "code_context": "code"},
                headers=h3,
            )
            assert r3.status_code == 422


@pytest.mark.anyio
async def test_audit_05_starter_code_entry_function_detected_even_with_sys_stdin(
    unauthenticated_client, candidate_headers, debug_setup
):
    """AUDIT-05: Solution leakage filter detects starter code entry function even if candidate code uses sys.stdin."""
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )

    # Candidate uses sys.stdin in their code context
    candidate_code_with_stdin = "import sys\nraw = sys.stdin.read()\ndef my_code(): pass"

    # Gemini leaks the starter code entry function definition: def binary_search(
    leaked_ai_text = "def binary_search(arr, target):\n    low, high = 0, len(arr) - 1\n    return -1"
    mock_resp = GeminiResponse(
        text=leaked_ai_text,
        usage=GeminiUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
        model_id="gemini-3.8-flash",
    )

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=100):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, return_value=mock_resp):
            res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "How do I implement binary search?", "code_context": candidate_code_with_stdin},
                headers=candidate_headers,
            )
            assert res.status_code == 200
            # Leaked entry function was caught and redacted!
            assert "withheld by the assessment integrity filter" in res.json()["ai_response"]


def test_audit_06_inline_and_unfenced_patch_directives_detected():
    """AUDIT-06: SolutionLeakageFilter catches direct inline replacements and patch directives."""
    # Direct inline assignment with patch directive
    res1 = SolutionLeakageFilter.filter_response(
        raw_text="You should write `low = mid + 1` instead of updating low to mid.",
        entry_function="binary_search",
        language="python",
    )
    assert res1.is_leaked is True

    # Return statement replacement
    res2 = SolutionLeakageFilter.filter_response(
        raw_text="Fix the bug by writing `return mid` when target matches.",
        entry_function="binary_search",
        language="python",
    )
    assert res2.is_leaked is True

    # Ordinary conceptual hint without code replacement
    res3 = SolutionLeakageFilter.filter_response(
        raw_text="Consider how the search window shrinks when mid is evaluated. The boundaries must exclude mid.",
        entry_function="binary_search",
        language="python",
    )
    assert res3.is_leaked is False


def test_audit_07_javascript_arrow_function_leakage_detected():
    """AUDIT-07: SolutionLeakageFilter catches JavaScript functions and arrow functions."""
    # Fenced arrow function
    fenced_js = "```javascript\nconst helper = (arr, t) => {\n  return arr.indexOf(t);\n};\n```"
    res1 = SolutionLeakageFilter.filter_response(
        raw_text=fenced_js,
        entry_function="search",
        language="javascript",
    )
    assert res1.is_leaked is True

    # Unfenced arrow function
    unfenced_js = "You can define const solve = (x, y) => x + y to calculate the result."
    res2 = SolutionLeakageFilter.filter_response(
        raw_text=unfenced_js,
        entry_function="search",
        language="javascript",
    )
    assert res2.is_leaked is True

    # Conceptual JavaScript hint without function definitions
    conceptual_js = "In JavaScript, use array.length to get the element count and compare using strict equality."
    res3 = SolutionLeakageFilter.filter_response(
        raw_text=conceptual_js,
        entry_function="search",
        language="javascript",
    )
    assert res3.is_leaked is False


@pytest.mark.anyio
async def test_audit_08_challenge_specific_context_limits_and_unicode_bytes(
    unauthenticated_client, candidate_headers, debug_setup, db
):
    """AUDIT-08: Enforces challenge-specific max_context_bytes measuring UTF-8 bytes."""
    assessment, challenge, _, _, _ = debug_setup

    # Configure a strict challenge limit: 1024 bytes
    config = db.query(DebugChallengeConfig).filter(DebugChallengeConfig.challenge_id == challenge.id).first()
    config.max_context_bytes = 1024
    db.commit()

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )

    # 400 characters of 3-byte Unicode: "🚀" is 4 bytes, "€" is 3 bytes
    # 400 * 3 = 1200 bytes (> 1024 limit)
    oversized_unicode = "€" * 400
    res_oversized = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
        json={"candidate_message": "Help with Unicode", "code_context": oversized_unicode},
        headers=candidate_headers,
    )
    assert res_oversized.status_code == 422
    assert "exceeds maximum allowable limit (1024 bytes)" in res_oversized.json()["error"]["message"]

    # 200 characters of 3-byte Unicode = 600 bytes (<= 1024 limit)
    valid_unicode = "€" * 200
    mock_resp = GeminiResponse(
        text="Unicode is valid.",
        usage=GeminiUsage(prompt_tokens=50, completion_tokens=10, total_tokens=60),
        model_id="gemini-3.8-flash",
    )
    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=50):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, return_value=mock_resp):
            res_valid = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Help with Unicode", "code_context": valid_unicode},
                headers=candidate_headers,
            )
            assert res_valid.status_code == 200


@pytest.mark.anyio
async def test_audit_01_stale_in_flight_lock_auto_reaped_after_timeout(
    unauthenticated_client, candidate_headers, debug_setup, db
):
    """AUDIT-01: An orphaned in-flight lock from an abrupt crash is auto-reaped after timeout window."""
    from datetime import datetime, timedelta, timezone

    assessment, challenge, _, _, candidate = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    session_id = uuid.UUID(start_res.json()["session_id"])

    # Simulate an orphaned in-flight interaction created 30s ago (crash before settlement/recovery)
    stale_time = datetime.now(timezone.utc) - timedelta(seconds=30)
    session = db.query(DebugSession).filter(DebugSession.id == session_id).first()
    session.in_flight_requests = 1
    session.budget_reserved_tokens = 300
    session.ai_requests_used = 1

    stale_interaction = DebugAIInteraction(
        session_id=session.id,
        request_index=1,
        request_status="pending",
        candidate_message="Old inquiry before crash",
        code_context="code",
        idempotency_key="stale-key-1",
        prompt_tokens=100,
        total_tokens=100,
        created_at=stale_time,
    )
    db.add(stale_interaction)
    db.commit()

    # Now candidate makes a new query with fresh key.
    # The system should detect stale in-flight lock, reap it to outcome_unknown, and succeed!
    mock_resp = GeminiResponse(
        text="Fresh answer after lock reap.",
        usage=GeminiUsage(prompt_tokens=80, completion_tokens=20, total_tokens=100),
        model_id="gemini-3.8-flash",
    )
    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=80):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, return_value=mock_resp):
            res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "New question", "code_context": "code"},
                headers=candidate_headers,
            )
            assert res.status_code == 200
            assert "Fresh answer" in res.json()["ai_response"]

    # Verify old interaction was transitioned to outcome_unknown
    db.refresh(stale_interaction)
    assert stale_interaction.request_status == "outcome_unknown"


@pytest.mark.anyio
async def test_audit_02_idempotency_terminal_status_reproduction_matrix(
    unauthenticated_client, candidate_headers, debug_setup, db
):
    """AUDIT-02: Repeated idempotency keys reproduce terminal HTTP outcomes without calling Gemini."""
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    session_id = uuid.UUID(start_res.json()["session_id"])

    # Insert test interactions for all terminal statuses
    status_expectations = {
        "success": 200,
        "filtered_leakage": 200,
        "provider_error": 503,
        "upstream_timeout": 504,
        "settlement_failed": 500,
        "outcome_unknown": 504,
    }

    mock_never_called = AsyncMock()
    with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", mock_never_called):
        for idx, (term_status, expected_code) in enumerate(status_expectations.items(), start=1):
            key = f"matrix-key-{term_status}"
            inter = DebugAIInteraction(
                session_id=session_id,
                request_index=idx + 10,
                request_status=term_status,
                candidate_message=f"Question for {term_status}",
                code_context="code",
                ai_response=f"Recorded response for {term_status}",
                idempotency_key=key,
                prompt_tokens=50,
                completion_tokens=20,
                total_tokens=70,
            )
            db.add(inter)
            db.commit()

            headers = dict(candidate_headers)
            headers["Idempotency-Key"] = key
            res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": f"Repeat {term_status}", "code_context": "code"},
                headers=headers,
            )
            assert res.status_code == expected_code, f"Status {term_status} expected HTTP {expected_code}, got {res.status_code}"
            if expected_code == 200:
                assert res.json()["ai_response"] == f"Recorded response for {term_status}"

        # Gemini was NEVER invoked for any of these repeated keys
        mock_never_called.assert_not_called()


@pytest.mark.anyio
async def test_unknown_provider_outcome_consumes_full_reservation(
    unauthenticated_client, candidate_headers, debug_setup, db
):
    """Regression: Uncertain provider outcome consumes the full outstanding reservation into total_tokens_used."""
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    session_id = uuid.UUID(start_res.json()["session_id"])

    # Mock count_tokens to 100.
    # Default challenge max_output_tokens is 150.
    # Total reserved = 100 + 150 = 250 tokens.
    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=100):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, side_effect=GeminiTimeoutError("Provider timeout")):
            res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Will it timeout?", "code_context": "code"},
                headers=candidate_headers,
            )
            assert res.status_code == 504

    session = db.query(DebugSession).filter(DebugSession.id == session_id).first()
    db.refresh(session)
    assert session.in_flight_requests == 0
    assert session.budget_reserved_tokens == 0
    # Full reservation (100 prompt + 150 completion = 250 tokens) must be billed
    assert session.prompt_tokens_used == 100
    assert session.completion_tokens_used == 150
    assert session.total_tokens_used == 250

    interaction = db.query(DebugAIInteraction).filter(DebugAIInteraction.session_id == session_id).first()
    assert interaction.request_status == "upstream_timeout"
    assert interaction.total_tokens == 250


@pytest.mark.anyio
async def test_stale_worker_fenced_after_reaping_preserves_new_lock_and_tokens(
    unauthenticated_client, candidate_headers, debug_setup, db
):
    """
    Regression: Late Gemini response arriving after stale-lock reaping is fenced out:
    1. Returns 504 Gateway Timeout
    2. Does NOT overwrite interaction status (remains outcome_unknown)
    3. Does NOT clear newer in-flight request lock
    4. Does NOT double-bill tokens
    """
    from datetime import datetime, timedelta, timezone

    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    session_id = uuid.UUID(start_res.json()["session_id"])
    session = db.query(DebugSession).filter(DebugSession.id == session_id).first()

    mock_resp = GeminiResponse(
        text="A late response that arrived after reaping.",
        usage=GeminiUsage(prompt_tokens=100, completion_tokens=30, total_tokens=130),
        model_id="gemini-3.8-flash",
    )

    async def late_gemini_call(*args, **kwargs):
        # Simulate worker delay during which auto-reaper reaps the pending interaction
        # and a subsequent request starts and acquires in_flight_requests = 1
        inter = (
            db.query(DebugAIInteraction)
            .filter(DebugAIInteraction.session_id == session_id, DebugAIInteraction.request_status == "pending")
            .first()
        )
        if inter:
            inter.request_status = "outcome_unknown"
            inter.total_tokens = 250
            # Settle reaped tokens and simulate a NEW request taking the lock
            session.total_tokens_used = 250
            session.in_flight_requests = 1  # A new request took the lock
            session.budget_reserved_tokens = 250
            db.commit()
        return mock_resp

    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=100):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", side_effect=late_gemini_call):
            res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/ask",
                json={"candidate_message": "Delayed request", "code_context": "code"},
                headers=candidate_headers,
            )
            # Fenced worker must return 504 Gateway Timeout
            assert res.status_code == 504
            assert "Late provider response discarded" in res.json()["error"]["message"]

    # Verify database state was protected by fencing
    db.refresh(session)
    # The late worker must NOT have cleared the newer request's lock!
    assert session.in_flight_requests == 1
    # Tokens must NOT be double-billed (stays at 250 from reaper)
    assert session.total_tokens_used == 250

    # Interaction remains outcome_unknown (NOT overwritten to success)
    inter = db.query(DebugAIInteraction).filter(DebugAIInteraction.session_id == session_id).first()
    assert inter.request_status == "outcome_unknown"


@pytest.mark.anyio
async def test_recovery_idempotency_and_no_double_billing(
    unauthenticated_client, candidate_headers, debug_setup, db
):
    """
    Regression: Calling _recover_in_flight_session repeatedly on an already-settled interaction
    is strictly idempotent: tokens are not double-billed and unrelated in-flight locks are preserved.
    """
    assessment, challenge, _, _, _ = debug_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/debug/start",
        headers=candidate_headers,
    )
    session_id = uuid.UUID(start_res.json()["session_id"])
    session = db.query(DebugSession).filter(DebugSession.id == session_id).first()

    interaction = DebugAIInteraction(
        session_id=session.id,
        request_index=1,
        request_status="pending",
        candidate_message="Recovery test",
        code_context="code",
        idempotency_key="recov-key-1",
        prompt_tokens=100,
        total_tokens=100,
    )
    session.in_flight_requests = 1
    session.budget_reserved_tokens = 250
    session.ai_requests_used = 1
    db.add(interaction)
    db.commit()

    # First recovery: uncertain upstream timeout
    DebugAssistantService._recover_in_flight_session(
        db=db,
        session_id=session.id,
        interaction_id=interaction.id,
        failure_type="upstream_timeout",
        estimated_prompt_tokens=100,
        gemini_response=None,
        error_detail="Timeout 1",
    )

    db.refresh(session)
    db.refresh(interaction)
    assert session.in_flight_requests == 0
    assert session.budget_reserved_tokens == 0
    assert session.total_tokens_used == 250
    assert interaction.request_status == "upstream_timeout"

    # Now simulate that another request has started and holds in_flight_requests = 1
    session.in_flight_requests = 1
    session.budget_reserved_tokens = 300
    db.commit()

    # Second recovery call on the ALREADY-RECOVERED interaction
    DebugAssistantService._recover_in_flight_session(
        db=db,
        session_id=session.id,
        interaction_id=interaction.id,
        failure_type="upstream_timeout",
        estimated_prompt_tokens=100,
        gemini_response=None,
        error_detail="Timeout 2",
    )

    db.refresh(session)
    db.refresh(interaction)
    # Total tokens MUST NOT be double-billed
    assert session.total_tokens_used == 250
    # The active lock on session MUST NOT be wiped out
    assert session.in_flight_requests == 1
    assert session.budget_reserved_tokens == 300
    assert interaction.request_status == "upstream_timeout"


@pytest.mark.anyio
async def test_gemini_gateway_count_tokens_payload_and_http_classifications():
    """
    Verify GeminiGatewayClient:
    1. Wraps countTokens in generateContentRequest with systemInstruction when provided.
    2. Classifies HTTP 429 rate-limits as GeminiDefiniteError(status_code=429).
    3. Classifies network timeouts as GeminiTimeoutError.
    4. Never includes API key in exception messages.
    """
    import json
    import httpx
    from app.services.gemini_client import GeminiGatewayClient

    captured_requests: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append((str(request.url), body))
        if request.url.path.endswith(":countTokens"):
            assert "system_instruction" not in body
            assert "generateContentRequest" in body
            assert body["generateContentRequest"]["systemInstruction"] == {"parts": [{"text": "Coach instructions"}]}
            return httpx.Response(200, json={"totalTokens": 42})
        if "timeout-model" in str(request.url):
            raise httpx.ReadTimeout("Simulated read timeout")
        return httpx.Response(
            429,
            json={"error": {"code": 429, "message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}},
        )

    transport = httpx.MockTransport(handler)
    client = GeminiGatewayClient(
        api_key="AIza_fake_secret_key_for_test_only",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model="gemini-3.5-flash-lite",
    )

    real_async_client = httpx.AsyncClient

    def mock_client_factory(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    with patch("app.services.gemini_client.httpx.AsyncClient", side_effect=mock_client_factory):
        tokens = await client.count_tokens(
            contents=[{"role": "user", "parts": [{"text": "Why loop?"}]}],
            system_instruction="Coach instructions",
        )
        assert tokens == 42
        assert captured_requests[0][0].endswith("/models/gemini-3.5-flash-lite:countTokens")

        with pytest.raises(GeminiDefiniteError) as exc_429:
            await client.generate_content(contents=[{"role": "user", "parts": [{"text": "Help"}]}])
        assert exc_429.value.status_code == 429
        assert "AIza_fake_secret_key_for_test_only" not in str(exc_429.value)

        with pytest.raises(GeminiTimeoutError) as exc_to:
            await client.generate_content(
                contents=[{"role": "user", "parts": [{"text": "Help"}]}],
                model="timeout-model",
            )
        assert "AIza_fake_secret_key_for_test_only" not in str(exc_to.value)




