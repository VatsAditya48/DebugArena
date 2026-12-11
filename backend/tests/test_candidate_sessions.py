import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.core.security import hash_password
from app.models.assessment import Assessment
from app.models.challenge import Challenge
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.test_case import TestCase
from app.models.user import User
from runner import SubprocessCodeRunner


@pytest.fixture(autouse=True)
def mock_code_runner():
    """Autouse fixture providing authorized subprocess runner for candidate session unit tests."""
    runner = SubprocessCodeRunner(timeout_seconds=2.0, allow_untrusted_host_execution=True)
    with patch("app.services.evaluation.get_code_runner", return_value=runner):
        yield runner


@pytest.fixture
def org_and_users(db, recruiter):
    org = recruiter.memberships[0].organization

    candidate = User(
        email="candidate_tester@example.com",
        password_hash=hash_password("Pass123!"),
        full_name="Candidate Tester",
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
    db.commit()
    return org, recruiter, candidate


@pytest.fixture
def candidate_headers(unauthenticated_client, org_and_users):
    _, _, candidate = org_and_users
    login_res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": candidate.email, "password": "Pass123!"},
    )
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def recruiter_headers(unauthenticated_client, db, org_and_users):
    _, recruiter, _ = org_and_users
    # Reset recruiter password so we can login with known password
    recruiter.password_hash = hash_password("RecruiterPass123!")
    db.commit()

    login_res = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": recruiter.email, "password": "RecruiterPass123!"},
    )
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def published_assessment(db, org_and_users):
    org, recruiter, _ = org_and_users
    assessment = Assessment(
        organization_id=org.id,
        created_by=recruiter.id,
        title="Python Debugging Exam",
        language="Python",
        difficulty="medium",
        duration_minutes=45,
        question_count=1,
        status="published",
    )
    db.add(assessment)
    db.flush()

    challenge = Challenge(
        assessment_id=assessment.id,
        title="Fix Index Error",
        description="Fix the off-by-one error in the list lookup.",
        constraints="1 <= n <= 100",
        starter_code="def lookup(items, idx):",
        order_index=0,
    )
    db.add(challenge)
    db.flush()

    tc1 = TestCase(
        challenge_id=challenge.id,
        input="[1, 2, 3], 1",
        expected_output="2",
        is_hidden=False,
        points=10,
    )
    tc2 = TestCase(
        challenge_id=challenge.id,
        input="[1, 2, 3], 2",
        expected_output="3",
        is_hidden=True,
        points=10,
    )
    db.add_all([tc1, tc2])
    db.commit()
    db.refresh(assessment)
    return assessment


def test_start_session_success(unauthenticated_client, candidate_headers, published_assessment):
    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/start",
        headers=candidate_headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["assessment_id"] == str(published_assessment.id)
    assert data["title"] == "Python Debugging Exam"
    assert data["status"] == "in_progress"
    assert data["duration_minutes"] == 45
    assert data["time_remaining_seconds"] > 0
    assert len(data["challenges"]) == 1
    # Hidden test cases must be stripped
    assert len(data["challenges"][0]["test_cases"]) == 1
    assert data["challenges"][0]["test_cases"][0]["input"] == "[1, 2, 3], 1"


def test_start_session_resumes_existing_attempt(
    unauthenticated_client, candidate_headers, published_assessment
):
    res1 = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/start",
        headers=candidate_headers,
    )
    assert res1.status_code == 200
    attempt_id_1 = res1.json()["attempt_id"]

    res2 = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/start",
        headers=candidate_headers,
    )
    assert res2.status_code == 200
    attempt_id_2 = res2.json()["attempt_id"]

    assert attempt_id_1 == attempt_id_2


def test_cannot_start_draft_assessment(
    unauthenticated_client, candidate_headers, db, org_and_users
):
    org, recruiter, _ = org_and_users
    draft = Assessment(
        organization_id=org.id,
        created_by=recruiter.id,
        title="Draft Assessment",
        language="Python",
        difficulty="easy",
        duration_minutes=30,
        question_count=1,
        status="draft",
    )
    db.add(draft)
    db.commit()

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{draft.id}/start",
        headers=candidate_headers,
    )
    assert res.status_code == 404


def test_recruiter_cannot_start_assessment_as_candidate(
    unauthenticated_client, recruiter_headers, published_assessment
):
    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/start",
        headers=recruiter_headers,
    )
    assert res.status_code == 403


def test_get_session_details(
    unauthenticated_client, candidate_headers, published_assessment
):
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/start",
        headers=candidate_headers,
    )

    res = unauthenticated_client.get(
        f"/api/v1/candidate/assessments/{published_assessment.id}/session",
        headers=candidate_headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "in_progress"
    assert len(data["challenges"]) == 1


def test_submit_challenge_solution(
    unauthenticated_client, candidate_headers, published_assessment
):
    start_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/start",
        headers=candidate_headers,
    )
    challenge_id = start_res.json()["challenges"][0]["id"]

    payload = {
        "submitted_code": "def lookup(items, idx):\n    return items[idx]",
        "language": "Python",
    }
    submit_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/challenges/{challenge_id}/submit",
        json=payload,
        headers=candidate_headers,
    )
    assert submit_res.status_code == 200
    data = submit_res.json()
    assert data["challenge_id"] == challenge_id
    assert data["status"] in ("pending", "passed")
    assert data["total_test_cases"] == 2
    assert "return items[idx]" in data["submitted_code"]


def test_submit_to_invalid_challenge_returns_404(
    unauthenticated_client, candidate_headers, published_assessment
):
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/start",
        headers=candidate_headers,
    )
    fake_challenge = uuid.uuid4()

    res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/challenges/{fake_challenge}/submit",
        json={"submitted_code": "code", "language": "Python"},
        headers=candidate_headers,
    )
    assert res.status_code == 404


def test_finish_assessment(
    unauthenticated_client, candidate_headers, published_assessment
):
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/start",
        headers=candidate_headers,
    )

    finish_res = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/finish",
        headers=candidate_headers,
    )
    assert finish_res.status_code == 200
    data = finish_res.json()
    assert data["status"] == "submitted"
    assert data["completed_at"] is not None

    # Cannot finish again
    double_finish = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/finish",
        headers=candidate_headers,
    )
    assert double_finish.status_code == 409


def test_recruiter_can_view_assessment_attempts(
    unauthenticated_client, candidate_headers, recruiter_headers, published_assessment
):
    # Candidate starts and finishes
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/start",
        headers=candidate_headers,
    )
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/finish",
        headers=candidate_headers,
    )

    # Recruiter queries attempts
    recruiter_res = unauthenticated_client.get(
        f"/api/v1/assessments/{published_assessment.id}/attempts",
        headers=recruiter_headers,
    )
    assert recruiter_res.status_code == 200
    attempts = recruiter_res.json()
    assert len(attempts) == 1
    assert attempts[0]["candidate_email"] == "candidate_tester@example.com"
    assert attempts[0]["status"] == "submitted"
    attempt_id = attempts[0]["id"]

    # Recruiter queries specific attempt detail
    detail_res = unauthenticated_client.get(
        f"/api/v1/assessments/{published_assessment.id}/attempts/{attempt_id}",
        headers=recruiter_headers,
    )
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["id"] == attempt_id
    assert detail["candidate_email"] == "candidate_tester@example.com"

    # Candidate forbidden from accessing recruiter attempt detail endpoint
    forbidden_res = unauthenticated_client.get(
        f"/api/v1/assessments/{published_assessment.id}/attempts/{attempt_id}",
        headers=candidate_headers,
    )
    assert forbidden_res.status_code == 403


def test_list_candidate_assessments_and_session_mode_scoring(
    unauthenticated_client, candidate_headers, recruiter_headers, db, org_and_users, published_assessment
):
    org, recruiter, _ = org_and_users

    # Create a draft assessment (must NOT appear in candidate list)
    draft = Assessment(
        organization_id=org.id,
        created_by=recruiter.id,
        title="Hidden Draft Exam",
        language="Python",
        difficulty="easy",
        duration_minutes=20,
        question_count=1,
        status="draft",
    )
    # Create a published guided_debugging assessment
    guided = Assessment(
        organization_id=org.id,
        created_by=recruiter.id,
        title="Guided Debugging Exam",
        description="Fix loop boundary bug with AI coach.",
        language="Python",
        difficulty="hard",
        duration_minutes=60,
        question_count=1,
        status="published",
        mode="guided_debugging",
    )
    # Create another org's published assessment (must NOT appear)
    other_org = Organization(name="Beta Corp", slug="beta-corp", is_active=True)
    db.add_all([draft, guided, other_org])
    db.flush()
    other_asm = Assessment(
        organization_id=other_org.id,
        created_by=recruiter.id,
        title="Beta Secret Exam",
        language="Python",
        difficulty="easy",
        duration_minutes=30,
        question_count=1,
        status="published",
    )
    db.add(other_asm)
    db.commit()

    # Unauthenticated & recruiter blocked
    assert unauthenticated_client.get("/api/v1/candidate/assessments").status_code == 401
    assert unauthenticated_client.get("/api/v1/candidate/assessments", headers=recruiter_headers).status_code == 403

    # Candidate lists available assessments before starting
    list_res = unauthenticated_client.get("/api/v1/candidate/assessments", headers=candidate_headers)
    assert list_res.status_code == 200
    items = list_res.json()
    titles = {i["title"] for i in items}
    assert titles == {"Python Debugging Exam", "Guided Debugging Exam"}
    assert "Hidden Draft Exam" not in titles
    assert "Beta Secret Exam" not in titles

    # Verify hidden test inputs never leak in candidate assessment list
    raw_text = list_res.text
    assert "[1, 2, 3], 2" not in raw_text

    guided_item = next(i for i in items if i["title"] == "Guided Debugging Exam")
    assert guided_item["mode"] == "guided_debugging"
    assert guided_item["attempt_status"] == "not_started"
    assert guided_item["score"] is None

    std_item = next(i for i in items if i["title"] == "Python Debugging Exam")
    assert std_item["mode"] == "standard"
    assert std_item["total_points"] == 20

    # Start guided assessment & check mode/scoring fields in session response
    start_guided = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{guided.id}/start",
        headers=candidate_headers,
    )
    assert start_guided.status_code == 200
    assert start_guided.json()["mode"] == "guided_debugging"
    assert start_guided.json()["score"] == 0
    assert start_guided.json()["total_points"] == 0

    get_guided = unauthenticated_client.get(
        f"/api/v1/candidate/assessments/{guided.id}/session",
        headers=candidate_headers,
    )
    assert get_guided.status_code == 200
    assert get_guided.json()["mode"] == "guided_debugging"
    assert get_guided.json()["description"] == "Fix loop boundary bug with AI coach."

    # Start, submit, and finish standard assessment -> list reflects submitted score
    start_std = unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/start",
        headers=candidate_headers,
    )
    cid = start_std.json()["challenges"][0]["id"]
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/challenges/{cid}/submit",
        json={"submitted_code": "def lookup(items, idx):\n    return items[idx]", "language": "Python"},
        headers=candidate_headers,
    )
    unauthenticated_client.post(
        f"/api/v1/candidate/assessments/{published_assessment.id}/finish",
        headers=candidate_headers,
    )

    after_res = unauthenticated_client.get("/api/v1/candidate/assessments", headers=candidate_headers)
    assert after_res.status_code == 200
    after_std = next(i for i in after_res.json() if i["id"] == str(published_assessment.id))
    assert after_std["attempt_status"] == "submitted"
    assert after_std["score"] == 20
    assert after_std["total_points"] == 20
    assert after_std["completed_at"] is not None

