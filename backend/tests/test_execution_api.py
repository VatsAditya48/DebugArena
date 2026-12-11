import datetime
import uuid
from datetime import timezone
from unittest.mock import patch

import pytest

from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.assessment import Assessment
from app.models.challenge import Challenge
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.test_case import TestCase
from app.models.user import User
from runner import SubprocessCodeRunner, WorkerUnavailableError


@pytest.fixture
def test_setup(db, recruiter):
    org = recruiter.memberships[0].organization

    candidate = User(
        email="runner_candidate@example.com",
        password_hash=hash_password("Pass123!"),
        full_name="Runner Candidate",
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
        title="Execution Test Assessment",
        language="Python",
        difficulty="easy",
        duration_minutes=30,
        question_count=1,
        status="published",
    )
    db.add(assessment)
    db.flush()

    challenge = Challenge(
        assessment_id=assessment.id,
        title="Addition Bug",
        description="Fix the bug so it adds two numbers.",
        constraints="0 <= a, b <= 1000",
        starter_code="import sys\n# read and add",
        order_index=0,
    )
    db.add(challenge)
    db.flush()

    # Public test cases
    tc1 = TestCase(
        challenge_id=challenge.id,
        input="5\n10",
        expected_output="15",
        is_hidden=False,
        points=5,
    )
    tc2 = TestCase(
        challenge_id=challenge.id,
        input="100\n200",
        expected_output="300",
        is_hidden=False,
        points=5,
    )
    # Hidden test case (must NEVER be exposed or executed by candidate run endpoint)
    tc_hidden = TestCase(
        challenge_id=challenge.id,
        input="999\n1",
        expected_output="1000",
        is_hidden=True,
        points=10,
    )
    db.add_all([tc1, tc2, tc_hidden])
    db.commit()
    db.refresh(assessment)
    db.refresh(challenge)

    return assessment, challenge, candidate


@pytest.fixture
def candidate_headers(unauthenticated_client, test_setup):
    _, _, candidate = test_setup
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
    """Provides a SubprocessCodeRunner explicitly authorized for testing fixtures."""
    return SubprocessCodeRunner(timeout_seconds=2.0, allow_untrusted_host_execution=True)


# ---------------------------------------------------------------------------
# Security & Fallback Hardening Tests
# ---------------------------------------------------------------------------

def test_docker_mandatory_returns_503_when_daemon_unavailable(unauthenticated_client, candidate_headers, test_setup):
    """
    In production mode (code_runner_backend='docker'), if Docker daemon is not running,
    the API MUST return 503 Service Unavailable and NEVER silently fall back to host execution.
    """
    assessment, challenge, _ = test_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    # Force code_runner_backend to 'docker' and mock Docker as unavailable
    with patch.object(settings, "code_runner_backend", "docker"):
        with patch("runner.DockerCodeRunner.is_available", return_value=False):
            res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
                json={"language": "python", "source_code": "print('exploit')"},
                headers=candidate_headers,
            )
            assert res.status_code == 503
            detail = res.json()["error"]["message"]
            assert "unavailable" in detail.lower()
            assert "docker" in detail.lower()


def test_recruiter_forbidden_from_candidate_run(unauthenticated_client, recruiter_headers, test_setup):
    """Recruiters or non-candidate roles must be rejected with HTTP 403."""
    assessment, challenge, _ = test_setup

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
        json={"language": "python", "source_code": "print(1)"},
        headers=recruiter_headers,
    )
    assert res.status_code == 403
    assert "candidate access required" in res.json()["error"]["message"].lower()


def test_unauthenticated_request_rejected(unauthenticated_client, test_setup):
    """Unauthenticated execution attempts must be rejected with 401 or 403."""
    assessment, challenge, _ = test_setup

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
        json={"language": "python", "source_code": "print(1)"},
    )
    assert res.status_code in (401, 403)


def test_code_size_limit_rejected(unauthenticated_client, candidate_headers, test_setup):
    """Payloads exceeding maximum source code size (64KB) must be rejected with 422."""
    assessment, challenge, _ = test_setup

    huge_code = "# a" * 70000  # > 65536 bytes

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
        json={"language": "python", "source_code": huge_code},
        headers=candidate_headers,
    )
    assert res.status_code == 422


def test_custom_input_size_limit_rejected(unauthenticated_client, candidate_headers, test_setup):
    """Payloads exceeding maximum stdin input size (32KB) must be rejected with 422."""
    assessment, challenge, _ = test_setup

    huge_input = "x" * 40000  # > 32768 bytes

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
        json={"language": "python", "source_code": "print(1)", "custom_input": huge_input},
        headers=candidate_headers,
    )
    assert res.status_code == 422


def test_unsupported_language_rejected(unauthenticated_client, candidate_headers, test_setup):
    """Unsupported programming languages must be rejected with 422."""
    assessment, challenge, _ = test_setup

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
        json={"language": "rust", "source_code": "fn main() {}"},
        headers=candidate_headers,
    )
    assert res.status_code == 422


def test_challenge_not_in_assessment_returns_404(unauthenticated_client, candidate_headers, test_setup):
    """Validating that the requested challenge belongs to the specified assessment."""
    assessment, _, _ = test_setup
    foreign_challenge_id = uuid.uuid4()

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/challenges/{foreign_challenge_id}/run",
        json={"language": "python", "source_code": "print(1)"},
        headers=candidate_headers,
    )
    assert res.status_code == 404
    assert "not found" in res.json()["error"]["message"].lower()


def test_hidden_test_cases_never_exposed(unauthenticated_client, candidate_headers, test_setup, test_runner):
    """Hidden test cases and expected outputs must NEVER be returned to candidate."""
    assessment, challenge, _ = test_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    with patch("app.services.code_runner.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
            json={
                "language": "python",
                "source_code": "import sys\nlines = sys.stdin.read().split()\nprint(int(lines[0]) + int(lines[1]))",
            },
            headers=candidate_headers,
        )
        assert res.status_code == 200
        data = res.json()
        assert data["total_cases"] == 2
        # Ensure hidden test case is not exposed
        for tc in data["results"]:
            assert tc["input"] != "999\n1"
            assert tc["expected_output"] != "1000"


# ---------------------------------------------------------------------------
# Functional Execution Verification (Using Authorized Test Runner Fixtures)
# ---------------------------------------------------------------------------

def test_valid_python_execution_endpoint(unauthenticated_client, candidate_headers, test_setup, test_runner):
    assessment, challenge, _ = test_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    valid_code = "import sys\nlines = sys.stdin.read().split()\nprint(int(lines[0]) + int(lines[1]))"

    with patch("app.services.code_runner.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
            json={"language": "python", "source_code": valid_code},
            headers=candidate_headers,
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "passed"
        assert data["total_cases"] == 2
        assert data["passed_cases"] == 2
        assert len(data["results"]) == 2


def test_valid_javascript_execution_endpoint(unauthenticated_client, candidate_headers, test_setup, test_runner):
    assessment, challenge, _ = test_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    js_code = "const fs = require('fs'); const lines = fs.readFileSync(0, 'utf-8').trim().split(/\\s+/); console.log(Number(lines[0]) + Number(lines[1]));"

    with patch("app.services.code_runner.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
            json={"language": "javascript", "source_code": js_code},
            headers=candidate_headers,
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "passed"
        assert data["passed_cases"] == 2


def test_incorrect_output_execution(unauthenticated_client, candidate_headers, test_setup, test_runner):
    assessment, challenge, _ = test_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    buggy_code = "import sys\nlines = sys.stdin.read().split()\nprint(int(lines[0]) - int(lines[1]))"

    with patch("app.services.code_runner.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
            json={"language": "python", "source_code": buggy_code},
            headers=candidate_headers,
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "failed"
        assert data["passed_cases"] == 0
        assert data["results"][0]["passed"] is False


def test_syntax_error_execution(unauthenticated_client, candidate_headers, test_setup, test_runner):
    assessment, challenge, _ = test_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    syntax_error_code = "def add(:\n    print(1)"

    with patch("app.services.code_runner.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
            json={"language": "python", "source_code": syntax_error_code},
            headers=candidate_headers,
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "syntax_error"


def test_runtime_exception_execution(unauthenticated_client, candidate_headers, test_setup, test_runner):
    assessment, challenge, _ = test_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    runtime_error_code = "import sys\nlines = sys.stdin.read().split()\nprint(10 / 0)"

    with patch("app.services.code_runner.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
            json={"language": "python", "source_code": runtime_error_code},
            headers=candidate_headers,
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "runtime_error"


def test_infinite_loop_timeout_execution(unauthenticated_client, candidate_headers, test_setup, test_runner):
    assessment, challenge, _ = test_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    infinite_code = "while True:\n    pass"

    with patch("app.services.code_runner.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
            json={"language": "python", "source_code": infinite_code},
            headers=candidate_headers,
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "timeout"


def test_custom_input_execution(unauthenticated_client, candidate_headers, test_setup, test_runner):
    assessment, challenge, _ = test_setup

    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment.id}/start",
        headers=candidate_headers,
    )

    code = "import sys\nprint('GOT: ' + sys.stdin.read().strip())"

    with patch("app.services.code_runner.get_code_runner", return_value=test_runner):
        res = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment.id}/challenges/{challenge.id}/run",
            json={
                "language": "python",
                "source_code": code,
                "custom_input": "custom 42",
            },
            headers=candidate_headers,
        )
        assert res.status_code == 200
        data = res.json()
        assert data["total_cases"] == 1
        assert "GOT: custom 42" in data["results"][0]["actual_output"]
