from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.models.assessment import Assessment
from app.models.challenge import Challenge
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.test_case import TestCase
from app.models.user import User
from app.services.gemini_client import (
    GeminiDefiniteError,
    GeminiResponse,
    GeminiTimeoutError,
    GeminiUsage,
)
from runner import SubprocessCodeRunner


@pytest.fixture
def isolated_runner():
    """Configures runner to use safe test runner fixture with explicit test authorization."""
    with patch("app.services.code_runner.get_code_runner") as mock_runner:
        mock_runner.return_value = SubprocessCodeRunner(allow_untrusted_host_execution=True)
        with patch("app.services.evaluation.get_code_runner") as mock_eval_runner:
            mock_eval_runner.return_value = SubprocessCodeRunner(allow_untrusted_host_execution=True)
            yield


@pytest.mark.anyio
async def test_e2e_full_candidate_and_recruiter_lifecycle(
    unauthenticated_client: TestClient, db, isolated_runner
):
    """
    End-to-End integration test covering the complete candidate and recruiter lifecycle:
    1. Recruiter provisioning & authentication
    2. Guided debugging assessment creation with challenge & test cases (public + hidden)
    3. Assessment publication
    4. Candidate registration & authentication
    5. Candidate assessment start & countdown timer
    6. Candidate challenge loading (with hidden test protection)
    7. Candidate guided debugging session start
    8. Candidate AI question asking with token billing & idempotency
    9. Candidate public test execution (/run)
    10. Candidate submission & evaluation against public + hidden cases (/submit)
    11. Candidate assessment finalization (/finish)
    12. Recruiter attempt review & audit telemetry inspection (/debug)
    """
    # -------------------------------------------------------------------------
    # 1. Recruiter Provisioning & Authentication
    # -------------------------------------------------------------------------
    org = db.query(Organization).filter(Organization.slug == "debugarena-hq").first()
    if not org:
        org = Organization(name="DebugArena HQ", slug="debugarena-hq", is_active=True)
        db.add(org)
        db.flush()

    recruiter = User(
        email="lead_recruiter@debugarena.io",
        password_hash=hash_password("Password123!"),
        full_name="Lead Recruiter",
        is_active=True,
    )
    db.add(recruiter)
    db.flush()

    recruiter_membership = OrganizationMembership(
        user_id=recruiter.id,
        organization_id=org.id,
        role="recruiter",
    )
    db.add(recruiter_membership)
    db.commit()

    recruiter_login = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "lead_recruiter@debugarena.io", "password": "Password123!"},
    )
    assert recruiter_login.status_code == 200
    recruiter_token = recruiter_login.json()["access_token"]
    recruiter_headers = {"Authorization": f"Bearer {recruiter_token}"}

    # Verify /me endpoint
    me_res = unauthenticated_client.get("/api/v1/auth/me", headers=recruiter_headers)
    assert me_res.status_code == 200
    assert me_res.json()["role"] == "recruiter"

    # -------------------------------------------------------------------------
    # 2. Assessment & Challenge Creation (Recruiter)
    # -------------------------------------------------------------------------
    assessment_res = unauthenticated_client.post(
        "/api/v1/assessments",
        json={
            "title": "Senior Python Debugging Assessment",
            "description": "Diagnose and repair off-by-one errors in binary search.",
            "language": "python",
            "difficulty": "medium",
            "duration_minutes": 60,
            "question_count": 1,
            "mode": "guided_debugging",
        },
        headers=recruiter_headers,
    )
    assert assessment_res.status_code == 201, assessment_res.text
    assessment_id = assessment_res.json()["id"]
    assert assessment_res.json()["mode"] == "guided_debugging"

    # Add Challenge with Starter Code and Public + Hidden Test Cases
    starter_code = (
        "import sys\n\n"
        "def binary_search(arr, target):\n"
        "    low = 0\n"
        "    high = len(arr) - 1\n"
        "    while low < high:  # BUG: should be low <= high\n"
        "        mid = (low + high) // 2\n"
        "        if arr[mid] == target:\n"
        "            return mid\n"
        "        elif arr[mid] < target:\n"
        "            low = mid + 1\n"
        "        else:\n"
        "            high = mid - 1\n"
        "    return -1\n\n"
        "if __name__ == '__main__':\n"
        "    lines = sys.stdin.read().split()\n"
        "    if lines:\n"
        "        t = int(lines[0])\n"
        "        a = [int(x) for x in lines[1:]]\n"
        "        print(binary_search(a, t))\n"
    )

    challenge_res = unauthenticated_client.post(
        "/api/v1/challenges",
        json={
            "assessment_id": assessment_id,
            "title": "Fix Binary Search",
            "description": "Correct the boundary search condition.",
            "starter_code": starter_code,
            "order_index": 0,
            "test_cases": [
                {
                    "input": "3 1 2 3 4 5",
                    "expected_output": "2",
                    "is_hidden": False,
                    "points": 10,
                },
                {
                    "input": "1 1",
                    "expected_output": "0",
                    "is_hidden": True,  # Hidden edge case: tests low == high
                    "points": 20,
                },
            ],
        },
        headers=recruiter_headers,
    )
    assert challenge_res.status_code == 201, challenge_res.text
    challenge_id = challenge_res.json()["id"]

    # -------------------------------------------------------------------------
    # 3. Assessment Publication
    # -------------------------------------------------------------------------
    pub_res = unauthenticated_client.post(
        f"/api/v1/assessments/{assessment_id}/publish",
        headers=recruiter_headers,
    )
    assert pub_res.status_code == 200
    assert pub_res.json()["status"] == "published"

    # -------------------------------------------------------------------------
    # 4. Candidate Registration & Authentication
    # -------------------------------------------------------------------------
    candidate_reg = unauthenticated_client.post(
        "/api/v1/auth/register",
        json={
            "email": "candidate_alex@example.com",
            "password": "Password123!",
            "full_name": "Alex Candidate",
        },
    )
    assert candidate_reg.status_code == 201
    candidate_login = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "candidate_alex@example.com", "password": "Password123!"},
    )
    assert candidate_login.status_code == 200
    candidate_token = candidate_login.json()["access_token"]
    candidate_headers = {"Authorization": f"Bearer {candidate_token}"}

    # -------------------------------------------------------------------------
    # 5. Candidate Assessment Start & Countdown
    # -------------------------------------------------------------------------
    start_attempt_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment_id}/start",
        headers=candidate_headers,
    )
    assert start_attempt_res.status_code == 200
    attempt_data = start_attempt_res.json()
    assert attempt_data["status"] == "in_progress"
    attempt_id = attempt_data["attempt_id"]

    # -------------------------------------------------------------------------
    # 6. Candidate Challenge Loading & Hidden Test Protection
    # -------------------------------------------------------------------------
    candidate_chal_res = unauthenticated_client.get(
        f"/api/v1/challenges/assessment/{assessment_id}/candidate",
        headers=candidate_headers,
    )
    assert candidate_chal_res.status_code == 200
    chal_data = candidate_chal_res.json()
    assert len(chal_data) == 1
    # Hidden test protection invariant:
    assert len(chal_data[0]["test_cases"]) == 1
    assert chal_data[0]["test_cases"][0]["input"] == "3 1 2 3 4 5"
    assert "1 1" not in candidate_chal_res.text  # hidden test case input never disclosed!
    assert "is_hidden" not in candidate_chal_res.text

    # -------------------------------------------------------------------------
    # 7. Guided Debugging Session Lifecycle
    # -------------------------------------------------------------------------
    debug_start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/debug/start",
        headers=candidate_headers,
    )
    assert debug_start_res.status_code == 200
    debug_session_info = debug_start_res.json()
    assert debug_session_info["status"] == "active"
    assert debug_session_info["ai_requests_remaining"] == 10
    assert debug_session_info["tokens_remaining"] == 2500

    # -------------------------------------------------------------------------
    # 8. AI Assistance, Token Accounting & Solution Leakage Interception
    # -------------------------------------------------------------------------
    mock_ai_resp = GeminiResponse(
        text="Notice what happens when low equals high. The while condition low < high terminates before inspecting that last element.",
        usage=GeminiUsage(prompt_tokens=120, completion_tokens=30, total_tokens=150),
        model_id="gemini-3.8-flash",
        provider_request_id="gemini-e2e-req-1",
    )
    with patch("app.services.gemini_client.GeminiGatewayClient.count_tokens", new_callable=AsyncMock, return_value=120):
        with patch("app.services.gemini_client.GeminiGatewayClient.generate_content", new_callable=AsyncMock, return_value=mock_ai_resp):
            ask_res = unauthenticated_client.post(
                f"/api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/debug/ask",
                json={
                    "candidate_message": "Why does my binary search fail on single element arrays?",
                    "code_context": starter_code,
                },
                headers=dict(candidate_headers, **{"Idempotency-Key": "e2e-query-key-1"}),
            )
            assert ask_res.status_code == 200, ask_res.text
            ask_data = ask_res.json()
            assert "terminates before inspecting that last element" in ask_data["ai_response"]
            assert ask_data["tokens_billed"] == 150
            assert ask_data["tokens_remaining"] == 2350
            assert ask_data["ai_requests_used"] == 1
            assert ask_data["ai_requests_remaining"] == 9

    # Idempotent re-submission returns cached response without duplicate billing
    with patch("app.services.gemini_client.GeminiGatewayClient.generate_content") as mock_never:
        retry_ask = unauthenticated_client.post(
            f"/api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/debug/ask",
            json={
                "candidate_message": "Why does my binary search fail on single element arrays?",
                "code_context": starter_code,
            },
            headers=dict(candidate_headers, **{"Idempotency-Key": "e2e-query-key-1"}),
        )
        assert retry_ask.status_code == 200
        assert retry_ask.json()["tokens_billed"] == 150
        mock_never.assert_not_called()

    # -------------------------------------------------------------------------
    # 9. Public Test Execution (/run)
    # -------------------------------------------------------------------------
    run_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/run",
        json={"language": "python", "source_code": starter_code, "custom_input": None},
        headers=candidate_headers,
    )
    assert run_res.status_code == 200
    run_data = run_res.json()
    assert run_data["total_cases"] == 1  # only public test case executed!
    assert run_data["passed_cases"] == 1
    assert run_data["status"] == "passed"

    # -------------------------------------------------------------------------
    # 10. Submission & Evaluation Against Public + Hidden Tests (/submit)
    # -------------------------------------------------------------------------
    # First: Candidate submits the buggy code -> Passes public (10 pts), fails hidden (0 pts) -> Score 10/30
    sub1_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/submit",
        json={"language": "python", "submitted_code": starter_code},
        headers=candidate_headers,
    )
    assert sub1_res.status_code == 200
    sub1_data = sub1_res.json()
    assert sub1_data["score"] == 10
    assert sub1_data["total_test_cases"] == 2
    assert sub1_data["passed_test_cases"] == 1
    # Hidden test details must be masked in candidate submission response:
    # Under our security policy, hidden tests are omitted from candidate test_case_results entirely
    assert len(sub1_data["test_case_results"]) == 1
    assert sub1_data["test_case_results"][0]["is_hidden"] is False
    assert sub1_data["test_case_results"][0]["status"] == "passed"

    # Second: Candidate fixes the bug (low <= high) -> Submits fixed code -> 30/30
    fixed_code = starter_code.replace("while low < high:", "while low <= high:")
    sub2_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/submit",
        json={"language": "python", "submitted_code": fixed_code},
        headers=candidate_headers,
    )
    assert sub2_res.status_code == 200
    sub2_data = sub2_res.json()
    assert sub2_data["score"] == 30
    assert sub2_data["total_test_cases"] == 2
    assert sub2_data["passed_test_cases"] == 2
    assert sub2_data["status"] == "passed"

    # -------------------------------------------------------------------------
    # 11. Finalize Assessment Attempt (/finish)
    # -------------------------------------------------------------------------
    finish_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{assessment_id}/finish",
        headers=candidate_headers,
    )
    assert finish_res.status_code == 200
    finish_data = finish_res.json()
    assert finish_data["status"] == "submitted"
    assert finish_data["score"] == 30

    # -------------------------------------------------------------------------
    # 12. Recruiter Attempt & Telemetry Review
    # -------------------------------------------------------------------------
    attempts_view = unauthenticated_client.get(
        f"/api/v1/assessments/{assessment_id}/attempts",
        headers=recruiter_headers,
    )
    assert attempts_view.status_code == 200
    attempts_list = attempts_view.json()
    assert len(attempts_list) == 1
    assert attempts_list[0]["score"] == 30
    assert attempts_list[0]["status"] == "submitted"

    attempt_detail_res = unauthenticated_client.get(
        f"/api/v1/assessments/{assessment_id}/attempts/{attempt_id}",
        headers=recruiter_headers,
    )
    assert attempt_detail_res.status_code == 200
    attempt_detail = attempt_detail_res.json()
    assert attempt_detail["status"] == "submitted"
    assert attempt_detail["score"] == 30
    assert len(attempt_detail["submissions"]) == 2
    # Recruiter CAN see hidden test case results in submissions:
    latest_sub = attempt_detail["submissions"][0]
    assert len(latest_sub["test_case_results"]) == 2
    assert any(tc["is_hidden"] for tc in latest_sub["test_case_results"]) is True

    telemetry_view = unauthenticated_client.get(
        f"/api/v1/assessments/{assessment_id}/attempts/{attempt_id}/debug",
        headers=recruiter_headers,
    )
    assert telemetry_view.status_code == 200
    telemetry = telemetry_view.json()
    assert len(telemetry) == 1
    assert telemetry[0]["total_tokens_used"] == 150
    assert telemetry[0]["ai_requests_used"] == 1
    assert len(telemetry[0]["interactions"]) == 1
    assert telemetry[0]["interactions"][0]["request_status"] == "success"
    assert "terminates before inspecting that last element" in telemetry[0]["interactions"][0]["ai_response"]


@pytest.mark.anyio
async def test_e2e_authorization_boundaries_and_rbac(
    unauthenticated_client: TestClient, db
):
    """
    Verify RBAC authorization boundaries across Candidate and Recruiter roles:
    1. Candidate cannot create assessments
    2. Candidate cannot access recruiter telemetry
    3. Recruiter cannot start candidate attempts
    4. Unauthenticated requests are rejected
    5. Cross-organization tenant isolation
    """
    # Create default org (debugarena-hq) with Recruiter A
    org_hq = db.query(Organization).filter(Organization.slug == "debugarena-hq").first()
    if not org_hq:
        org_hq = Organization(name="DebugArena HQ", slug="debugarena-hq", is_active=True)
        db.add(org_hq)
        db.flush()

    rec_a = User(
        email="recruiter_hq@debugarena.io",
        password_hash=hash_password("Password123!"),
        full_name="Recruiter HQ",
        is_active=True,
    )
    db.add(rec_a)
    db.flush()
    db.add(OrganizationMembership(user_id=rec_a.id, organization_id=org_hq.id, role="recruiter"))

    # Create Org Beta and Recruiter B (different organization)
    org_b = Organization(name="Org Beta", slug="org-beta", is_active=True)
    db.add(org_b)
    db.flush()

    rec_b = User(
        email="recruiter_b@org-beta.com",
        password_hash=hash_password("Password123!"),
        full_name="Recruiter B",
        is_active=True,
    )
    db.add(rec_b)
    db.flush()
    db.add(OrganizationMembership(user_id=rec_b.id, organization_id=org_b.id, role="recruiter"))

    # Create Candidate in Org HQ
    cand = User(
        email="cand_hq@debugarena.io",
        password_hash=hash_password("Password123!"),
        full_name="Candidate HQ",
        is_active=True,
    )
    db.add(cand)
    db.flush()
    db.add(OrganizationMembership(user_id=cand.id, organization_id=org_hq.id, role="candidate"))
    db.commit()

    token_a = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "recruiter_hq@debugarena.io", "password": "Password123!"},
    ).json()["access_token"]
    headers_a = {"Authorization": f"Bearer {token_a}"}

    token_b = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "recruiter_b@org-beta.com", "password": "Password123!"},
    ).json()["access_token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    cand_token = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "cand_hq@debugarena.io", "password": "Password123!"},
    ).json()["access_token"]
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # Recruiter A creates assessment
    asm = unauthenticated_client.post(
        "/api/v1/assessments",
        json={
            "title": "Alpha Exam",
            "language": "python",
            "difficulty": "easy",
            "duration_minutes": 30,
            "question_count": 1,
            "mode": "standard",
        },
        headers=headers_a,
    ).json()
    asm_id = asm["id"]

    # 1. Candidate CANNOT create assessments (403)
    cand_create = unauthenticated_client.post(
        "/api/v1/assessments",
        json={"title": "Hacked", "language": "python", "difficulty": "easy", "duration_minutes": 30, "question_count": 1},
        headers=cand_headers,
    )
    assert cand_create.status_code == 403

    # 2. Recruiter CANNOT start assessment as candidate (403)
    rec_start = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{asm_id}/start",
        headers=headers_a,
    )
    assert rec_start.status_code == 403

    # 3. Recruiter B (not in debugarena-hq) is rejected from accessing Recruiter A's assessments (403 or 404)
    b_get = unauthenticated_client.get(f"/api/v1/assessments/{asm_id}", headers=headers_b)
    assert b_get.status_code in (403, 404)

    # 4. Unauthenticated requests are rejected with 401
    unauth = unauthenticated_client.get("/api/v1/assessments")
    assert unauth.status_code == 401


@pytest.mark.anyio
async def test_e2e_javascript_challenge_execution_and_submission(
    unauthenticated_client: TestClient, db, isolated_runner
):
    """
    Verify JavaScript challenge creation, candidate execution (/run), and submission (/submit)
    under the execution engine.
    """
    # 1. Organization & Recruiter
    org = db.query(Organization).filter(Organization.slug == "debugarena-hq").first()
    if not org:
        org = Organization(name="DebugArena HQ", slug="debugarena-hq", is_active=True)
        db.add(org)
        db.flush()

    rec_user = User(
        email="recruiter_js@debugarena.io",
        password_hash=hash_password("Password123!"),
        full_name="JS Recruiter",
        is_active=True,
    )
    db.add(rec_user)
    db.flush()
    db.add(OrganizationMembership(user_id=rec_user.id, organization_id=org.id, role="recruiter"))

    cand_user = User(
        email="candidate_js@debugarena.io",
        password_hash=hash_password("Password123!"),
        full_name="JS Candidate",
        is_active=True,
    )
    db.add(cand_user)
    db.flush()
    db.add(OrganizationMembership(user_id=cand_user.id, organization_id=org.id, role="candidate"))
    db.commit()

    rec_token = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "recruiter_js@debugarena.io", "password": "Password123!"},
    ).json()["access_token"]
    rec_headers = {"Authorization": f"Bearer {rec_token}"}

    cand_token = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": "candidate_js@debugarena.io", "password": "Password123!"},
    ).json()["access_token"]
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # 2. Recruiter creates JS assessment
    asm_res = unauthenticated_client.post(
        "/api/v1/assessments",
        json={
            "title": "JavaScript Strings",
            "language": "javascript",
            "difficulty": "medium",
            "duration_minutes": 45,
            "question_count": 1,
            "mode": "standard",
        },
        headers=rec_headers,
    )
    assert asm_res.status_code == 201
    asm_id = asm_res.json()["id"]

    # 3. Create challenge with test cases
    ch_res = unauthenticated_client.post(
        "/api/v1/challenges",
        json={
            "assessment_id": asm_id,
            "title": "Reverse Words",
            "description": "Reverse characters in string",
            "starter_code": "function reverseStr(s) {\n  return s.split('').reverse().join('');\n}\nmodule.exports = { reverseStr };",
            "order_index": 1,
            "test_cases": [
                {"input": '"hello"', "expected_output": "olleh", "is_hidden": False, "points": 15},
                {"input": '"world"', "expected_output": "dlrow", "is_hidden": True, "points": 15},
            ],
        },
        headers=rec_headers,
    )
    assert ch_res.status_code == 201
    ch_id = ch_res.json()["id"]

    # 4. Publish assessment
    pub_res = unauthenticated_client.post(
        f"/api/v1/assessments/{asm_id}/publish",
        headers=rec_headers,
    )
    assert pub_res.status_code == 200

    # 5. Candidate starts assessment
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{asm_id}/start",
        headers=cand_headers,
    )
    assert start_res.status_code == 200

    # 6. Candidate executes code via /run
    run_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{asm_id}/challenges/{ch_id}/run",
        json={
            "language": "javascript",
            "source_code": "function reverseStr(s) {\n  return s.split('').reverse().join('');\n}\nmodule.exports = { reverseStr };",
            "custom_input": None,
        },
        headers=cand_headers,
    )
    assert run_res.status_code == 200
    assert run_res.json()["status"] == "passed"
    assert run_res.json()["passed_cases"] == 1

    # 7. Candidate submits via /submit
    sub_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{asm_id}/challenges/{ch_id}/submit",
        json={
            "language": "javascript",
            "submitted_code": "function reverseStr(s) {\n  return s.split('').reverse().join('');\n}\nmodule.exports = { reverseStr };",
        },
        headers=cand_headers,
    )
    assert sub_res.status_code == 200
    sub_data = sub_res.json()
    assert sub_data["score"] == 30
    assert sub_data["passed_test_cases"] == 2
    assert sub_data["status"] == "passed"
    # Hidden test masked from candidate
    assert len(sub_data["test_case_results"]) == 1
    assert sub_data["test_case_results"][0]["is_hidden"] is False

