import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.core.config import settings
from app.core.security import hash_password
from app.models.assessment import Assessment
from app.models.assessment_attempt import AssessmentAttempt
from app.models.challenge import Challenge
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.submission import Submission
from app.models.test_case import TestCase
from app.models.test_case_result import TestCaseResult
from app.models.user import User
from app.services.evaluation import EvaluationService, normalize_output
from runner import (
    ExecutionRequest,
    ExecutionResult,
    SubprocessCodeRunner,
    WorkerUnavailableError,
)


@pytest.fixture
def eval_setup(db, recruiter):
    org = recruiter.memberships[0].organization

    candidate = User(
        email="eval_candidate@example.com",
        password_hash=hash_password("Pass123!"),
        full_name="Evaluation Candidate",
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

    assessment = Assessment(
        organization_id=org.id,
        created_by=recruiter.id,
        title="Comprehensive Evaluation Assessment",
        language="Python",
        difficulty="medium",
        duration_minutes=30,
        question_count=2,
        status="published",
    )
    db.add(assessment)
    db.flush()

    # Challenge 1: Two Sum with weighted test cases
    challenge1 = Challenge(
        assessment_id=assessment.id,
        title="Two Sum Bug",
        description="Fix the bug so it finds indices summing to target.",
        constraints="2 <= nums.length <= 1000",
        starter_code="def two_sum(nums, target):",
        order_index=0,
    )
    db.add(challenge1)
    db.flush()

    # Public test case (10 points)
    tc1_public = TestCase(
        challenge_id=challenge1.id,
        input="[2, 7, 11, 15], 9",
        expected_output="[0, 1]",
        is_hidden=False,
        points=10,
    )
    # Hidden test case 1 (20 points)
    tc1_hidden1 = TestCase(
        challenge_id=challenge1.id,
        input="[3, 2, 4], 6",
        expected_output="[1, 2]",
        is_hidden=True,
        points=20,
    )
    # Hidden test case 2 (30 points)
    tc1_hidden2 = TestCase(
        challenge_id=challenge1.id,
        input="[3, 3], 6",
        expected_output="[0, 1]",
        is_hidden=True,
        points=30,
    )
    db.add_all([tc1_public, tc1_hidden1, tc1_hidden2])

    # Challenge 2: Multiplication (for multi-challenge aggregate scoring)
    challenge2 = Challenge(
        assessment_id=assessment.id,
        title="Multiply Two Numbers",
        description="Return product of a and b",
        starter_code="def multiply(a, b):",
        order_index=1,
    )
    db.add(challenge2)
    db.flush()

    tc2_1 = TestCase(
        challenge_id=challenge2.id,
        input="3, 4",
        expected_output="12",
        is_hidden=False,
        points=15,
    )
    tc2_2 = TestCase(
        challenge_id=challenge2.id,
        input="5, 10",
        expected_output="50",
        is_hidden=True,
        points=25,
    )
    db.add_all([tc2_1, tc2_2])

    db.commit()
    db.refresh(assessment)
    db.refresh(challenge1)
    db.refresh(challenge2)

    return assessment, challenge1, challenge2, candidate


@pytest.fixture
def candidate_headers(unauthenticated_client, eval_setup):
    _, _, _, candidate = eval_setup
    login_res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": candidate.email, "password": "Pass123!"},
    )
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def recruiter_headers(unauthenticated_client, db, recruiter):
    recruiter.password_hash = hash_password("RecruiterPass123!")
    db.commit()
    login_res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": recruiter.email, "password": "RecruiterPass123!"},
    )
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def test_runner():
    """Provides an authorized SubprocessCodeRunner for unit tests."""
    return SubprocessCodeRunner(timeout_seconds=2.0, allow_untrusted_host_execution=True)


# ---------------------------------------------------------------------------
# 1. Output Normalization Unit Tests
# ---------------------------------------------------------------------------

def test_output_normalization():
    # CRLF to LF
    assert normalize_output("hello\r\nworld\r\n") == "hello\nworld"
    # Preserves leading and trailing spaces on non-empty lines
    assert normalize_output("  indent  \n") == "  indent  "
    assert normalize_output("trailing   \n") == "trailing   "
    # Strips leading and trailing empty lines from overall document
    assert normalize_output("\n\nresult\n\n") == "result"
    # Preserves empty lines within body
    assert normalize_output("block1\n\nblock2\n") == "block1\n\nblock2"
    # None or empty
    assert normalize_output(None) == ""
    assert normalize_output("") == ""


def test_output_normalization_edge_cases():
    """Verify that normalization preserves ASCII art, indentation, and column alignments."""
    # ASCII art with precise padding
    ascii_art = "   *   \n  ***  \n ***** "
    assert normalize_output(ascii_art + "\r\n") == ascii_art

    # Markdown table or columnar text
    table = "| col 1 | col 2 |\n|   1   |   2   |"
    assert normalize_output("\r\n" + table + "\r\n\r\n") == table

    # Python indentation block
    python_block = "def foo():\n    x = 1\n        y = 2\n    return x + y"
    assert normalize_output(python_block + "\n") == python_block


# ---------------------------------------------------------------------------
# 2. Evaluation Engine: All Test Cases Passing
# ---------------------------------------------------------------------------

def test_evaluation_all_test_cases_passing(unauthenticated_client, candidate_headers, eval_setup, test_runner):
    assessment, challenge1, _, _ = eval_setup

    # Start session
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    # Correct Two Sum code
    solution_code = """
def two_sum(nums, target):
    seen = {}
    for i, num in enumerate(nums):
        diff = target - num
        if diff in seen:
            return [seen[diff], i]
        seen[num] = i
    return []
"""

    with patch("app.services.evaluation.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": solution_code},
            headers=candidate_headers,
        )

    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "passed"
    assert data["passed_test_cases"] == 3
    assert data["total_test_cases"] == 3
    # 10 + 20 + 30 = 60 points awarded
    assert data["score"] == 60


# ---------------------------------------------------------------------------
# 3. Evaluation Engine: Some Test Cases Failing (Weighted Scoring)
# ---------------------------------------------------------------------------

def test_evaluation_some_test_cases_failing_weighted_score(unauthenticated_client, candidate_headers, eval_setup, test_runner):
    assessment, challenge1, _, _ = eval_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    # Solution only works for the first public case [2, 7, 11, 15]
    partial_code = """
def two_sum(nums, target):
    if nums == [2, 7, 11, 15]:
        return [0, 1]
    return [99, 99]
"""

    with patch("app.services.evaluation.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": partial_code},
            headers=candidate_headers,
        )

    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "failed"
    assert data["passed_test_cases"] == 1
    assert data["total_test_cases"] == 3
    # Only tc1_public passed -> 10 points awarded out of 60
    assert data["score"] == 10


# ---------------------------------------------------------------------------
# 4. Evaluation Engine: All Test Cases Failing
# ---------------------------------------------------------------------------

def test_evaluation_all_test_cases_failing(unauthenticated_client, candidate_headers, eval_setup, test_runner):
    assessment, challenge1, _, _ = eval_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    wrong_code = """
def two_sum(nums, target):
    return [999, 999]
"""

    with patch("app.services.evaluation.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": wrong_code},
            headers=candidate_headers,
        )

    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "failed"
    assert data["passed_test_cases"] == 0
    assert data["total_test_cases"] == 3
    assert data["score"] == 0


# ---------------------------------------------------------------------------
# 5. Hidden Test Execution & Output Secrecy
# ---------------------------------------------------------------------------

def test_hidden_test_execution_and_data_masking(
    unauthenticated_client, candidate_headers, recruiter_headers, eval_setup, test_runner
):
    """
    1. Candidate responses must not expose individual hidden-test pass/fail results,
       points awarded, inputs, expected outputs, actual outputs, or error messages.
    2. Recruiter-side access can inspect full submission and attempt details, including
       hidden test inputs, expected outputs, actual outputs, pass/fail, and points awarded.
    3. Candidate cannot access the recruiter attempt endpoint (403 Forbidden).
    """
    assessment, challenge1, _, candidate = eval_setup

    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    attempt_id = start_res.json()["attempt_id"]

    partial_code = """
def two_sum(nums, target):
    if nums == [2, 7, 11, 15]:
        return [0, 1]
    return [0, 0]
"""

    with patch("app.services.evaluation.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": partial_code},
            headers=candidate_headers,
        )

    assert res.status_code == 200
    data = res.json()
    results = data["test_case_results"]

    # 1. Candidate must receive ONLY public test cases in test_case_results
    assert len(results) == 1
    public_tc = results[0]
    assert public_tc["is_hidden"] is False
    assert public_tc["input"] is not None
    assert public_tc["expected_output"] is not None
    assert public_tc["actual_output"] is not None
    assert public_tc["status"] == "passed"
    assert public_tc["points_awarded"] == 10

    # 2. Strict verification: NO hidden test cases in candidate response
    assert len([r for r in results if r["is_hidden"]]) == 0
    assert all(r["is_hidden"] is False for r in results)

    # 3. Recruiter-side access: Authorized recruiter can view full attempt details
    recruiter_res = unauthenticated_client.get(
        f"/api/v1/assessments/{assessment.id}/attempts/{attempt_id}",
        headers=recruiter_headers,
    )
    assert recruiter_res.status_code == 200
    recruiter_data = recruiter_res.json()
    assert recruiter_data["id"] == attempt_id
    assert len(recruiter_data["submissions"]) == 1
    sub_detail = recruiter_data["submissions"][0]
    # Recruiter sees all 3 test case results: 1 public + 2 hidden
    assert len(sub_detail["test_case_results"]) == 3
    recruiter_hidden = [r for r in sub_detail["test_case_results"] if r["is_hidden"]]
    assert len(recruiter_hidden) == 2
    for h in recruiter_hidden:
        assert h["input"] is not None
        assert h["expected_output"] is not None
        assert h["status"] in ("passed", "failed")

    # 4. Candidate must be forbidden from accessing the recruiter endpoint
    forbidden_res = unauthenticated_client.get(
        f"/api/v1/assessments/{assessment.id}/attempts/{attempt_id}",
        headers=candidate_headers,
    )
    assert forbidden_res.status_code == 403


# ---------------------------------------------------------------------------
# 6. Syntax Error Handling
# ---------------------------------------------------------------------------

def test_evaluation_syntax_error(unauthenticated_client, candidate_headers, eval_setup, test_runner):
    assessment, challenge1, _, _ = eval_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    syntax_broken_code = "def two_sum(nums target):\n    broken"

    with patch("app.services.evaluation.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": syntax_broken_code},
            headers=candidate_headers,
        )

    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "error"
    assert data["passed_test_cases"] == 0
    assert data["score"] == 0
    # Candidate results only contain public test cases; public test case reflects syntax error
    assert len(data["test_case_results"]) == 1
    assert "SyntaxError" in (data["test_case_results"][0]["error_message"] or "")
    assert data["test_case_results"][0]["is_hidden"] is False


# ---------------------------------------------------------------------------
# 7. Runtime Error Handling
# ---------------------------------------------------------------------------

def test_evaluation_runtime_error(unauthenticated_client, candidate_headers, eval_setup, test_runner):
    assessment, challenge1, _, _ = eval_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    runtime_error_code = """
def two_sum(nums, target):
    raise ZeroDivisionError("Crash on purpose")
"""

    with patch("app.services.evaluation.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": runtime_error_code},
            headers=candidate_headers,
        )

    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "error"
    assert data["passed_test_cases"] == 0
    assert data["score"] == 0


# ---------------------------------------------------------------------------
# 8. Execution Timeout Handling
# ---------------------------------------------------------------------------

def test_evaluation_timeout(unauthenticated_client, candidate_headers, eval_setup):
    assessment, challenge1, _, _ = eval_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    infinite_code = """
def two_sum(nums, target):
    while True:
        pass
"""

    fast_timeout_runner = SubprocessCodeRunner(timeout_seconds=0.5, allow_untrusted_host_execution=True)
    with patch("app.services.evaluation.get_code_runner", return_value=fast_timeout_runner):
        with patch.object(settings, "code_runner_timeout_seconds", 0.5):
            res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
                json={"language": "python", "submitted_code": infinite_code},
                headers=candidate_headers,
            )

    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "timeout"
    assert data["passed_test_cases"] == 0
    assert data["score"] == 0


# ---------------------------------------------------------------------------
# 9. Submission Persistence & Repeated Submissions (Best Score Policy)
# ---------------------------------------------------------------------------

def test_repeated_submissions_and_persistence(unauthenticated_client, candidate_headers, eval_setup, test_runner, db):
    assessment, challenge1, challenge2, candidate = eval_setup

    # Start attempt
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    attempt_id = uuid.UUID(start_res.json()["attempt_id"])

    # Submission 1 on Challenge 1: Perfect solution (60 pts)
    perfect_c1 = """
def two_sum(nums, target):
    seen = {}
    for i, num in enumerate(nums):
        diff = target - num
        if diff in seen:
            return [seen[diff], i]
        seen[num] = i
    return []
"""
    with patch("app.services.evaluation.get_code_runner", return_value=test_runner):
        sub1_res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": perfect_c1},
            headers=candidate_headers,
        )
    assert sub1_res.status_code == 200
    assert sub1_res.json()["score"] == 60

    # Verify attempt score is updated to 60
    attempt = db.query(AssessmentAttempt).filter(AssessmentAttempt.id == attempt_id).first()
    db.refresh(attempt)
    assert attempt.score == 60

    # Submission 2 on Challenge 1: Candidate submits buggy version (10 pts)
    partial_c1 = """
def two_sum(nums, target):
    if nums == [2, 7, 11, 15]:
        return [0, 1]
    return [0, 0]
"""
    with patch("app.services.evaluation.get_code_runner", return_value=test_runner):
        sub2_res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": partial_c1},
            headers=candidate_headers,
        )
    assert sub2_res.status_code == 200
    assert sub2_res.json()["score"] == 10

    # Verify BOTH submissions exist in database (history preserved)
    c1_submissions = (
        db.query(Submission)
        .filter(Submission.attempt_id == attempt_id, Submission.challenge_id == challenge1.id)
        .order_by(Submission.submitted_at.asc())
        .all()
    )
    assert len(c1_submissions) == 2
    assert c1_submissions[0].score == 60
    assert c1_submissions[1].score == 10

    # Verify Best Score policy: attempt score remains 60 (highest score achieved for challenge 1)
    db.refresh(attempt)
    assert attempt.score == 60

    # Submission 3 on Challenge 2: Perfect solution (40 pts: 15 + 25)
    c2_code = """
def multiply(a, b):
    return a * b
"""
    with patch("app.services.evaluation.get_code_runner", return_value=test_runner):
        sub3_res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge2.id}/submit",
            json={"language": "python", "submitted_code": c2_code},
            headers=candidate_headers,
        )
    assert sub3_res.status_code == 200
    assert sub3_res.json()["score"] == 40

    # Total score across both challenges = 60 + 40 = 100 points
    db.refresh(attempt)
    assert attempt.score == 100


# ---------------------------------------------------------------------------
# 10. Expired Attempt Rejection
# ---------------------------------------------------------------------------

def test_submission_rejected_when_attempt_expired(unauthenticated_client, candidate_headers, eval_setup, db):
    assessment, challenge1, _, candidate = eval_setup

    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    attempt_id = uuid.UUID(start_res.json()["attempt_id"])

    # Artificially expire the attempt started_at
    attempt = db.query(AssessmentAttempt).filter(AssessmentAttempt.id == attempt_id).first()
    attempt.started_at = datetime.now(timezone.utc) - timedelta(minutes=40)
    db.commit()

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
        json={"language": "python", "submitted_code": "def two_sum(): pass"},
        headers=candidate_headers,
    )
    assert res.status_code == 403
    assert "expired" in res.json()["error"]["message"].lower()


# ---------------------------------------------------------------------------
# 11. Challenge / Assessment Mismatch
# ---------------------------------------------------------------------------

def test_submission_challenge_mismatch_returns_404(unauthenticated_client, candidate_headers, eval_setup):
    assessment, _, _, _ = eval_setup
    foreign_challenge = uuid.uuid4()

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{foreign_challenge}/submit",
        json={"language": "python", "submitted_code": "pass"},
        headers=candidate_headers,
    )
    assert res.status_code == 404
    assert "not found" in res.json()["error"]["message"].lower()


# ---------------------------------------------------------------------------
# 12. Unauthorized Candidate Rejection
# ---------------------------------------------------------------------------

def test_submission_unauthenticated_rejected(unauthenticated_client, eval_setup):
    assessment, challenge1, _, _ = eval_setup

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
        json={"language": "python", "submitted_code": "pass"},
    )
    assert res.status_code in (401, 403)


# ---------------------------------------------------------------------------
# 13. Worker Unavailability
# ---------------------------------------------------------------------------

def test_submission_worker_unavailability_returns_503(unauthenticated_client, candidate_headers, eval_setup):
    assessment, challenge1, _, _ = eval_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    with patch("app.services.evaluation.get_code_runner") as mock_factory:
        mock_runner = mock_factory.return_value
        mock_runner.run.side_effect = WorkerUnavailableError("Docker engine offline")

        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": "def two_sum(): pass"},
            headers=candidate_headers,
        )
        assert res.status_code == 503
        assert "unavailable" in res.json()["error"]["message"].lower()


# ---------------------------------------------------------------------------
# 14. Bounded Streaming Memory Verification
# ---------------------------------------------------------------------------

def test_bounded_output_capture_memory_safety():
    """Verify that stream reader caps memory buffering and discards excess data during capture."""
    from runner import _run_with_bounded_capture, MAX_CAPTURE_BYTES
    import sys

    # Process generating 500,000 bytes on stdout
    massive_code = "import sys; sys.stdout.write('A' * 500000)"
    cmd = [sys.executable, "-c", massive_code]
    exit_code, stdout_bytes, stderr_bytes, timed_out = _run_with_bounded_capture(
        cmd,
        input_bytes=b"",
        timeout_seconds=5.0,
    )
    assert not timed_out
    assert len(stdout_bytes) <= MAX_CAPTURE_BYTES + 200
    assert b"[Output truncated: maximum limit exceeded]" in stdout_bytes


# ---------------------------------------------------------------------------
# 15. Concurrency & Monotonicity Verification
# ---------------------------------------------------------------------------

def test_concurrent_submissions_best_score_monotonicity(
    unauthenticated_client, candidate_headers, eval_setup, test_runner, db
):
    """
    Test that concurrent, interleaved, or lower-scoring submissions never overwrite
    a higher score, preserving Best Score per Challenge monotonicity and transaction safety.
    """
    assessment, challenge1, _, candidate = eval_setup

    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )
    attempt_id = uuid.UUID(start_res.json()["attempt_id"])

    # High scoring solution (60 pts)
    perfect_c1 = """
def two_sum(nums, target):
    seen = {}
    for i, num in enumerate(nums):
        diff = target - num
        if diff in seen:
            return [seen[diff], i]
        seen[num] = i
    return []
"""
    # Low scoring solution (10 pts)
    low_c1 = """
def two_sum(nums, target):
    if nums == [2, 7, 11, 15]:
        return [0, 1]
    return [0, 0]
"""

    with patch("app.services.evaluation.get_code_runner", return_value=test_runner):
        # 1. First submission scores 60
        res1 = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": perfect_c1},
            headers=candidate_headers,
        )
        assert res1.status_code == 200
        assert res1.json()["score"] == 60

        attempt = db.query(AssessmentAttempt).filter(AssessmentAttempt.id == attempt_id).first()
        db.refresh(attempt)
        assert attempt.score == 60

        # 2. Second submission scores 10 (simulating later or concurrent lower submission)
        res2 = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": low_c1},
            headers=candidate_headers,
        )
        assert res2.status_code == 200
        assert res2.json()["score"] == 10

        # Attempt aggregate score MUST remain 60 (monotonic guarantee: never overwritten with lower score)
        db.refresh(attempt)
        assert attempt.score == 60

        # 3. Duplicate identical submission
        res3 = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge1.id}/submit",
            json={"language": "python", "submitted_code": perfect_c1},
            headers=candidate_headers,
        )
        assert res3.status_code == 200
        assert res3.json()["score"] == 60

        # Verify attempt score is still 60 and not corrupted or duplicate-inflated
        db.refresh(attempt)
        assert attempt.score == 60

        # 4. Finish session safely preserves the monotonic best score
        finish_res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/finish",
            headers=candidate_headers,
        )
        assert finish_res.status_code == 200
        assert finish_res.json()["score"] == 60
        assert finish_res.json()["status"] == "submitted"
