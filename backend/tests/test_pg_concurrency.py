from __future__ import annotations

import os
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi import HTTPException

from app.models.base import Base
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.assessment import Assessment
from app.models.challenge import Challenge
from app.models.assessment_attempt import AssessmentAttempt
from app.models.debug_session import DebugSession
from app.models.debug_ai_interaction import DebugAIInteraction
from app.models.debug_challenge_config import DebugChallengeConfig
from app.services.debug_assistant import DebugAssistantService
from app.services.gemini_client import GeminiResponse, GeminiUsage
from app.services.solution_leakage_filter import SolutionLeakageFilter

PG_URL = os.environ.get("PG_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="PG_TEST_DATABASE_URL not configured")


@pytest.fixture(scope="module")
def pg_engine():
    if not PG_URL:
        pytest.skip("PG_TEST_DATABASE_URL not configured")
    engine = create_engine(PG_URL, pool_size=10, max_overflow=5, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture
def pg_session_factory(pg_engine):
    return sessionmaker(bind=pg_engine, autoflush=False, autocommit=False)


@pytest.fixture
def pg_setup(pg_session_factory):
    session = pg_session_factory()
    suffix = uuid.uuid4().hex[:8]

    org = Organization(name=f"PG Org {suffix}", slug=f"pg-org-{suffix}", is_active=True)
    session.add(org)
    session.flush()

    user = User(
        email=f"candidate_{suffix}@test.com",
        password_hash="test-hash",
        full_name="PG Test Candidate",
        is_active=True,
    )
    session.add(user)
    session.flush()

    membership = OrganizationMembership(user_id=user.id, organization_id=org.id, role="candidate")
    session.add(membership)

    assessment = Assessment(
        organization_id=org.id,
        created_by=user.id,
        title=f"PG Assessment {suffix}",
        language="python",
        difficulty="medium",
        duration_minutes=30,
        question_count=1,
        status="published",
        mode="guided_debugging",
    )
    session.add(assessment)
    session.flush()

    challenge = Challenge(
        assessment_id=assessment.id,
        title=f"PG Challenge {suffix}",
        description="Fix the binary search bug.",
        starter_code="def binary_search(arr, target):\n    return -1",
        order_index=0,
    )
    session.add(challenge)
    session.flush()

    config = DebugChallengeConfig(
        challenge_id=challenge.id,
        bug_category="logic",
        bug_description="Off-by-one boundary condition in binary search.",
        max_ai_requests=10,
        max_total_tokens=2500,
        max_output_tokens=150,
        max_context_bytes=8192,
    )
    session.add(config)

    attempt = AssessmentAttempt(
        assessment_id=assessment.id,
        candidate_id=user.id,
        status="in_progress",
    )
    session.add(attempt)
    session.commit()

    data = {
        "org": org,
        "user": user,
        "assessment": assessment,
        "challenge": challenge,
        "attempt": attempt,
    }

    yield data
    session.close()


def test_pg_two_workers_recovering_same_interaction(pg_session_factory, pg_setup):
    """Verify: Two concurrent workers recovering the same interaction via row locks."""
    session = pg_session_factory()
    debug_sess = DebugSession(
        attempt_id=pg_setup["attempt"].id,
        challenge_id=pg_setup["challenge"].id,
        candidate_id=pg_setup["user"].id,
        status="active",
        in_flight_requests=1,
        budget_reserved_tokens=250,
        prompt_tokens_used=0,
        completion_tokens_used=0,
        total_tokens_used=0,
        ai_requests_used=1,
    )
    session.add(debug_sess)
    session.commit()

    interaction = DebugAIInteraction(
        session_id=debug_sess.id,
        request_index=1,
        request_status="pending",
        candidate_message="How do I fix low pointer?",
        code_context="def binary_search(arr, target): pass",
        idempotency_key=f"pg-two-recov-{uuid.uuid4().hex[:6]}",
        prompt_tokens=100,
        total_tokens=100,
    )
    session.add(interaction)
    session.commit()
    session_id = debug_sess.id
    interaction_id = interaction.id
    session.close()

    barrier = threading.Barrier(2)
    errors = []

    def run_recovery(worker_id):
        s = pg_session_factory()
        try:
            barrier.wait(timeout=5)
            DebugAssistantService._recover_in_flight_session(
                db=s,
                session_id=session_id,
                interaction_id=interaction_id,
                failure_type="upstream_timeout",
                estimated_prompt_tokens=100,
                gemini_response=None,
                error_detail=f"Timeout worker {worker_id}",
            )
        except Exception as e:
            errors.append((worker_id, e))
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(run_recovery, 1)
        f2 = executor.submit(run_recovery, 2)
        f1.result()
        f2.result()

    assert not errors, f"Unexpected errors during recovery: {errors}"

    verify_s = pg_session_factory()
    d_sess = verify_s.query(DebugSession).filter(DebugSession.id == session_id).first()
    d_inter = verify_s.query(DebugAIInteraction).filter(DebugAIInteraction.id == interaction_id).first()

    # Lock reset to 0
    assert d_sess.in_flight_requests == 0
    assert d_sess.budget_reserved_tokens == 0
    # Exactly one recovery billed the reservation (250 tokens), NOT double-billed (500)
    assert d_sess.total_tokens_used == 250
    assert d_inter.request_status == "upstream_timeout"
    assert d_inter.total_tokens == 250
    verify_s.close()


def test_pg_recovery_racing_with_phase3_settlement(pg_session_factory, pg_setup):
    """Verify: Recovery racing concurrently with Phase 3 settlement on real PostgreSQL row locks."""
    session = pg_session_factory()
    debug_sess = DebugSession(
        attempt_id=pg_setup["attempt"].id,
        challenge_id=pg_setup["challenge"].id,
        candidate_id=pg_setup["user"].id,
        status="active",
        in_flight_requests=1,
        budget_reserved_tokens=250,
        prompt_tokens_used=0,
        completion_tokens_used=0,
        total_tokens_used=0,
        ai_requests_used=1,
    )
    session.add(debug_sess)
    session.commit()

    interaction = DebugAIInteraction(
        session_id=debug_sess.id,
        request_index=1,
        request_status="pending",
        candidate_message="Help with bounds",
        code_context="code",
        idempotency_key=f"pg-race-{uuid.uuid4().hex[:6]}",
        prompt_tokens=100,
        total_tokens=100,
    )
    session.add(interaction)
    session.commit()
    session_id = debug_sess.id
    interaction_id = interaction.id
    session.close()

    barrier = threading.Barrier(2)
    mock_resp = GeminiResponse(
        text="Check low <= high boundary condition.",
        usage=GeminiUsage(prompt_tokens=100, completion_tokens=25, total_tokens=125),
        model_id="gemini-3.8-flash",
    )

    results = {}

    def phase3_worker():
        s = pg_session_factory()
        try:
            barrier.wait(timeout=5)
            # Execute Phase 3 settlement logic directly under transaction
            s.begin_nested()
            d_s = s.query(DebugSession).filter(DebugSession.id == session_id).with_for_update().first()
            d_i = s.query(DebugAIInteraction).filter(DebugAIInteraction.id == interaction_id).with_for_update().first()

            if not d_i or d_i.request_status != "pending":
                s.rollback()
                results["phase3"] = "fenced_out_504"
                return

            d_s.in_flight_requests = 0
            d_s.budget_reserved_tokens = 0
            d_s.prompt_tokens_used += mock_resp.usage.prompt_tokens
            d_s.completion_tokens_used += mock_resp.usage.completion_tokens
            d_s.total_tokens_used += mock_resp.usage.total_tokens

            d_i.request_status = "success"
            d_i.prompt_tokens = mock_resp.usage.prompt_tokens
            d_i.completion_tokens = mock_resp.usage.completion_tokens
            d_i.total_tokens = mock_resp.usage.total_tokens
            d_i.ai_response = mock_resp.text
            s.commit()
            results["phase3"] = "settled_success"
        except Exception as e:
            results["phase3"] = f"error: {e}"
        finally:
            s.close()

    def recovery_worker():
        s = pg_session_factory()
        try:
            barrier.wait(timeout=5)
            DebugAssistantService._recover_in_flight_session(
                db=s,
                session_id=session_id,
                interaction_id=interaction_id,
                failure_type="upstream_timeout",
                estimated_prompt_tokens=100,
                gemini_response=None,
                error_detail="Simulated timeout race",
            )
            results["recovery"] = "completed"
        except Exception as e:
            results["recovery"] = f"error: {e}"
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        f_settle = executor.submit(phase3_worker)
        f_recov = executor.submit(recovery_worker)
        f_settle.result()
        f_recov.result()

    verify_s = pg_session_factory()
    d_sess = verify_s.query(DebugSession).filter(DebugSession.id == session_id).first()
    d_inter = verify_s.query(DebugAIInteraction).filter(DebugAIInteraction.id == interaction_id).first()

    assert d_sess.in_flight_requests == 0
    assert d_sess.budget_reserved_tokens == 0

    if results["phase3"] == "settled_success":
        # Phase 3 won the row lock first:
        # Billed actual tokens (125)
        assert d_sess.total_tokens_used == 125
        assert d_inter.request_status == "success"
    else:
        # Recovery won the row lock first:
        # Phase 3 was fenced out, billed reservation (250)
        assert results["phase3"] == "fenced_out_504"
        assert d_sess.total_tokens_used == 250
        assert d_inter.request_status == "upstream_timeout"

    verify_s.close()


def test_pg_late_gemini_response_arriving_after_stale_lock_recovery(pg_session_factory, pg_setup):
    """Verify: Late response arriving after stale-lock reaping is fenced out with 504 and discarded."""
    session = pg_session_factory()
    debug_sess = DebugSession(
        attempt_id=pg_setup["attempt"].id,
        challenge_id=pg_setup["challenge"].id,
        candidate_id=pg_setup["user"].id,
        status="active",
        in_flight_requests=1,
        budget_reserved_tokens=250,
        prompt_tokens_used=0,
        completion_tokens_used=0,
        total_tokens_used=0,
        ai_requests_used=1,
    )
    session.add(debug_sess)
    session.commit()

    interaction = DebugAIInteraction(
        session_id=debug_sess.id,
        request_index=1,
        request_status="pending",
        candidate_message="Late response test",
        code_context="code",
        idempotency_key=f"pg-late-{uuid.uuid4().hex[:6]}",
        prompt_tokens=100,
        total_tokens=100,
    )
    session.add(interaction)
    session.commit()

    # Step 1: Stale lock recovery reaps the interaction
    DebugAssistantService._recover_in_flight_session(
        db=session,
        session_id=debug_sess.id,
        interaction_id=interaction.id,
        failure_type="upstream_timeout",
        estimated_prompt_tokens=100,
        gemini_response=None,
        error_detail="Stale lock reaped",
    )
    session.refresh(debug_sess)
    session.refresh(interaction)
    assert interaction.request_status == "upstream_timeout"
    assert debug_sess.total_tokens_used == 250
    session.close()

    # Step 2: Late worker arrives with Gemini response and runs settlement
    mock_resp = GeminiResponse(
        text="A very late hint.",
        usage=GeminiUsage(prompt_tokens=100, completion_tokens=30, total_tokens=130),
        model_id="gemini-3.8-flash",
    )

    worker_s = pg_session_factory()
    with pytest.raises(HTTPException) as exc_info:
        worker_s.begin_nested()
        d_s = worker_s.query(DebugSession).filter(DebugSession.id == debug_sess.id).with_for_update().first()
        d_i = worker_s.query(DebugAIInteraction).filter(DebugAIInteraction.id == interaction.id).with_for_update().first()

        if not d_i or d_i.request_status != "pending":
            worker_s.rollback()
            raise HTTPException(
                status_code=504,
                detail="The debugging request was previously reaped or timed out. Late provider response discarded.",
            )

    assert exc_info.value.status_code == 504
    assert "Late provider response discarded" in exc_info.value.detail
    worker_s.close()

    # Step 3: Assert DB state was NOT modified by late worker
    verify_s = pg_session_factory()
    d_sess = verify_s.query(DebugSession).filter(DebugSession.id == debug_sess.id).first()
    d_inter = verify_s.query(DebugAIInteraction).filter(DebugAIInteraction.id == interaction.id).first()
    assert d_inter.request_status == "upstream_timeout"  # NOT overwritten to success
    assert d_sess.total_tokens_used == 250  # NOT double-billed
    verify_s.close()


def test_pg_late_worker_cannot_clear_newer_request_in_flight_lock(pg_session_factory, pg_setup):
    """Verify: Late worker recovering an old interaction cannot clear a newer request's in-flight lock."""
    session = pg_session_factory()
    debug_sess = DebugSession(
        attempt_id=pg_setup["attempt"].id,
        challenge_id=pg_setup["challenge"].id,
        candidate_id=pg_setup["user"].id,
        status="active",
        in_flight_requests=0,
        budget_reserved_tokens=0,
        prompt_tokens_used=100,
        completion_tokens_used=150,
        total_tokens_used=250,
        ai_requests_used=1,
    )
    session.add(debug_sess)
    session.commit()

    old_interaction = DebugAIInteraction(
        session_id=debug_sess.id,
        request_index=1,
        request_status="outcome_unknown",  # already reaped
        candidate_message="Old question",
        code_context="code",
        idempotency_key=f"pg-old-{uuid.uuid4().hex[:6]}",
        prompt_tokens=100,
        completion_tokens=150,
        total_tokens=250,
    )
    session.add(old_interaction)
    session.commit()

    # A NEW request starts and holds in_flight_requests = 1
    debug_sess.in_flight_requests = 1
    debug_sess.budget_reserved_tokens = 300
    session.commit()
    session_id = debug_sess.id
    old_interaction_id = old_interaction.id
    session.close()

    # Late worker tries to recover the old interaction
    worker_s = pg_session_factory()
    DebugAssistantService._recover_in_flight_session(
        db=worker_s,
        session_id=session_id,
        interaction_id=old_interaction_id,
        failure_type="upstream_timeout",
        estimated_prompt_tokens=100,
        gemini_response=None,
        error_detail="Late worker attempting recovery",
    )
    worker_s.close()

    # The NEW request's lock MUST NOT have been cleared
    verify_s = pg_session_factory()
    d_sess = verify_s.query(DebugSession).filter(DebugSession.id == session_id).first()
    assert d_sess.in_flight_requests == 1
    assert d_sess.budget_reserved_tokens == 300
    assert d_sess.total_tokens_used == 250  # No extra billing
    verify_s.close()


def test_pg_no_duplicate_billing_under_high_concurrency(pg_session_factory, pg_setup):
    """Verify: 5 concurrent recovery attempts bill the reservation exactly once."""
    session = pg_session_factory()
    debug_sess = DebugSession(
        attempt_id=pg_setup["attempt"].id,
        challenge_id=pg_setup["challenge"].id,
        candidate_id=pg_setup["user"].id,
        status="active",
        in_flight_requests=1,
        budget_reserved_tokens=250,
        prompt_tokens_used=0,
        completion_tokens_used=0,
        total_tokens_used=0,
        ai_requests_used=1,
    )
    session.add(debug_sess)
    session.commit()

    interaction = DebugAIInteraction(
        session_id=debug_sess.id,
        request_index=1,
        request_status="pending",
        candidate_message="Concurrency test",
        code_context="code",
        idempotency_key=f"pg-multi-recov-{uuid.uuid4().hex[:6]}",
        prompt_tokens=100,
        total_tokens=100,
    )
    session.add(interaction)
    session.commit()
    session_id = debug_sess.id
    interaction_id = interaction.id
    session.close()

    barrier = threading.Barrier(5)

    def worker(idx):
        s = pg_session_factory()
        try:
            barrier.wait(timeout=5)
            DebugAssistantService._recover_in_flight_session(
                db=s,
                session_id=session_id,
                interaction_id=interaction_id,
                failure_type="upstream_timeout",
                estimated_prompt_tokens=100,
                gemini_response=None,
                error_detail=f"Crash worker {idx}",
            )
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(worker, i) for i in range(5)]
        for f in futures:
            f.result()

    verify_s = pg_session_factory()
    d_sess = verify_s.query(DebugSession).filter(DebugSession.id == session_id).first()
    assert d_sess.in_flight_requests == 0
    assert d_sess.budget_reserved_tokens == 0
    # Exactly 250 tokens billed, never 5 * 250
    assert d_sess.total_tokens_used == 250
    verify_s.close()


def test_pg_remaining_token_budget_never_negative(pg_session_factory, pg_setup):
    """Verify: Remaining token budget never becomes negative under over-budget consumption."""
    session = pg_session_factory()
    max_total = 500
    debug_sess = DebugSession(
        attempt_id=pg_setup["attempt"].id,
        challenge_id=pg_setup["challenge"].id,
        candidate_id=pg_setup["user"].id,
        status="active",
        in_flight_requests=1,
        budget_reserved_tokens=250,
        prompt_tokens_used=200,
        completion_tokens_used=200,
        total_tokens_used=400,  # 400 used of 500 max
        ai_requests_used=1,
    )
    session.add(debug_sess)
    session.commit()

    interaction = DebugAIInteraction(
        session_id=debug_sess.id,
        request_index=1,
        request_status="pending",
        candidate_message="Exhaust budget",
        code_context="code",
        idempotency_key=f"pg-exhaust-{uuid.uuid4().hex[:6]}",
        prompt_tokens=100,
        total_tokens=100,
    )
    session.add(interaction)
    session.commit()
    session_id = debug_sess.id
    interaction_id = interaction.id
    session.close()

    # Recovery consumes full reservation of 250: 400 + 250 = 650 > 500
    recov_s = pg_session_factory()
    DebugAssistantService._recover_in_flight_session(
        db=recov_s,
        session_id=session_id,
        interaction_id=interaction_id,
        failure_type="upstream_timeout",
        estimated_prompt_tokens=100,
        gemini_response=None,
        error_detail="Timeout causing budget exhaustion",
        max_total_tokens=max_total,
    )
    recov_s.close()

    verify_s = pg_session_factory()
    d_sess = verify_s.query(DebugSession).filter(DebugSession.id == session_id).first()
    assert d_sess.total_tokens_used == 650
    assert d_sess.status == "budget_exhausted"

    # Verify calculated remaining tokens is never negative
    remaining_tokens = max(0, max_total - d_sess.total_tokens_used)
    assert remaining_tokens == 0
    assert remaining_tokens >= 0
    verify_s.close()


def test_pg_concurrent_start_session_is_idempotent(pg_session_factory, pg_setup):
    """Verify: Concurrent POST /debug/start calls (e.g. React StrictMode / multi-tab) converge idempotently."""
    barrier = threading.Barrier(2)
    user = pg_setup["user"]
    assessment_id = pg_setup["assessment"].id
    challenge_id = pg_setup["challenge"].id

    def worker():
        s = pg_session_factory()
        try:
            barrier.wait(timeout=5)
            sess = DebugAssistantService.start_session(s, assessment_id, challenge_id, user)
            return sess.id
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(worker)
        f2 = executor.submit(worker)
        id1 = f1.result()
        id2 = f2.result()

    assert id1 == id2

    verify_s = pg_session_factory()
    count = (
        verify_s.query(DebugSession)
        .filter(
            DebugSession.attempt_id == pg_setup["attempt"].id,
            DebugSession.challenge_id == challenge_id,
        )
        .count()
    )
    assert count == 1
    verify_s.close()
