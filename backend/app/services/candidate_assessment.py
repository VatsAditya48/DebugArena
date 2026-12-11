from __future__ import annotations

import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy.orm import Session, selectinload, with_loader_criteria

from app.models.assessment import Assessment
from app.models.assessment_attempt import AssessmentAttempt
from app.models.challenge import Challenge
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.submission import Submission
from app.models.test_case import TestCase
from app.models.user import User
from app.repositories.submission import SubmissionRepository
from app.schemas.candidate_assessment import (
    AssessmentFinishResponse,
    AssessmentSessionResponse,
    CandidateAssessmentListItem,
    CandidateChallengeItem,
    CandidateTestCaseItem,
    RecruiterAttemptDetail,
    RecruiterAttemptSummary,
    RecruiterSubmissionDetail,
    RecruiterTestCaseResultItem,
    SubmissionCreate,
    SubmissionResponse,
)
from app.services.evaluation import EvaluationService

# Ensure code-runner directory is available for import
CODE_RUNNER_DIR = Path(__file__).resolve().parents[3] / "code-runner"
if str(CODE_RUNNER_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_RUNNER_DIR))

from runner import WorkerUnavailableError


class CandidateAssessmentService:

    @staticmethod
    def _get_candidate_organization_id(db: Session, candidate: User) -> uuid.UUID:
        membership = (
            db.query(OrganizationMembership)
            .join(Organization)
            .filter(
                OrganizationMembership.user_id == candidate.id,
                Organization.is_active.is_(True),
            )
            .first()
        )
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No active organization membership found",
            )
        return membership.organization_id

    @staticmethod
    def _get_published_assessment(
        db: Session, assessment_id: uuid.UUID, organization_id: uuid.UUID | None = None
    ) -> Assessment:
        query = db.query(Assessment).filter(
            Assessment.id == assessment_id,
            Assessment.status == "published",
        )
        if organization_id is not None:
            query = query.filter(Assessment.organization_id == organization_id)
        assessment = query.first()
        if not assessment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Published assessment not found",
            )
        return assessment

    @staticmethod
    def list_available_assessments(
        db: Session,
        candidate: User,
    ) -> list[CandidateAssessmentListItem]:
        org_id = CandidateAssessmentService._get_candidate_organization_id(db, candidate)
        assessments = (
            db.query(Assessment)
            .options(selectinload(Assessment.challenges).selectinload(Challenge.test_cases))
            .filter(
                Assessment.organization_id == org_id,
                Assessment.status == "published",
            )
            .order_by(Assessment.created_at.desc())
            .all()
        )
        attempts = (
            db.query(AssessmentAttempt)
            .filter(AssessmentAttempt.candidate_id == candidate.id)
            .all()
        )
        attempt_map = {a.assessment_id: a for a in attempts}
        now = datetime.now(timezone.utc)
        expired_changed = False

        items: list[CandidateAssessmentListItem] = []
        for assessment in assessments:
            attempt = attempt_map.get(assessment.id)
            computed_total_points = sum(
                tc.points
                for c in assessment.challenges
                for tc in c.test_cases
            )
            attempt_status = "not_started"
            score = None
            attempt_id = None
            started_at = None
            completed_at = None
            total_points = computed_total_points

            if attempt:
                attempt_id = attempt.id
                started_at = attempt.started_at
                if started_at and started_at.tzinfo is None:
                    started_at = started_at.replace(tzinfo=timezone.utc)
                expires_at = (
                    started_at + timedelta(minutes=assessment.duration_minutes)
                    if started_at
                    else None
                )
                if attempt.status == "in_progress" and expires_at and now >= expires_at:
                    attempt.status = "expired"
                    attempt.completed_at = now
                    expired_changed = True

                attempt_status = attempt.status
                score = attempt.score
                total_points = attempt.total_points if attempt.total_points > 0 else computed_total_points
                completed_at = attempt.completed_at

            items.append(
                CandidateAssessmentListItem(
                    id=assessment.id,
                    title=assessment.title,
                    description=assessment.description,
                    language=assessment.language,
                    difficulty=assessment.difficulty,
                    duration_minutes=assessment.duration_minutes,
                    question_count=assessment.question_count,
                    challenges_count=len(assessment.challenges),
                    mode=assessment.mode,
                    attempt_id=attempt_id,
                    attempt_status=attempt_status,
                    score=score,
                    total_points=total_points,
                    started_at=started_at,
                    completed_at=completed_at,
                )
            )

        if expired_changed:
            db.commit()

        return items

    @staticmethod
    def _load_candidate_challenges(
        db: Session, assessment_id: uuid.UUID
    ) -> list[CandidateChallengeItem]:
        challenges = (
            db.query(Challenge)
            .options(
                selectinload(Challenge.test_cases),
                with_loader_criteria(
                    TestCase,
                    TestCase.is_hidden.is_(False),
                ),
            )
            .filter(Challenge.assessment_id == assessment_id)
            .order_by(Challenge.order_index.asc())
            .execution_options(populate_existing=True)
            .all()
        )

        return [
            CandidateChallengeItem(
                id=c.id,
                title=c.title,
                description=c.description,
                constraints=c.constraints,
                starter_code=c.starter_code,
                order_index=c.order_index,
                test_cases=[
                    CandidateTestCaseItem(
                        id=tc.id,
                        input=tc.input,
                        expected_output=tc.expected_output,
                        points=tc.points,
                    )
                    for tc in c.test_cases
                ],
            )
            for c in challenges
        ]

    @staticmethod
    def start_or_resume_session(
        db: Session,
        assessment_id: uuid.UUID,
        candidate: User,
    ) -> AssessmentSessionResponse:
        org_id = CandidateAssessmentService._get_candidate_organization_id(db, candidate)
        assessment = CandidateAssessmentService._get_published_assessment(db, assessment_id, org_id)
        now = datetime.now(timezone.utc)

        attempt = SubmissionRepository.get_attempt(db, assessment_id, candidate.id)

        if attempt:
            if attempt.status != "in_progress":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Assessment attempt is already {attempt.status}",
                )

            # Check if duration has elapsed
            duration_delta = timedelta(minutes=assessment.duration_minutes)
            started_at = attempt.started_at
            if started_at.tzinfo is None:
                started_at = started_at.replace(tzinfo=timezone.utc)
            expires_at = started_at + duration_delta

            if now >= expires_at:
                attempt.status = "expired"
                attempt.completed_at = now
                db.commit()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Assessment time limit has expired",
                )

            remaining_seconds = max(0, int((expires_at - now).total_seconds()))
        else:
            # Calculate total points available across all challenges
            total_points = sum(
                tc.points
                for c in assessment.challenges
                for tc in c.test_cases
            )

            attempt = AssessmentAttempt(
                assessment_id=assessment.id,
                candidate_id=candidate.id,
                status="in_progress",
                total_points=total_points,
                score=0,
                started_at=now,
            )
            SubmissionRepository.create_attempt(db, attempt)
            db.commit()
            db.refresh(attempt)

            expires_at = now + timedelta(minutes=assessment.duration_minutes)
            remaining_seconds = int((expires_at - now).total_seconds())

        challenges = CandidateAssessmentService._load_candidate_challenges(db, assessment.id)

        started_at_out = attempt.started_at
        if started_at_out.tzinfo is None:
            started_at_out = started_at_out.replace(tzinfo=timezone.utc)

        return AssessmentSessionResponse(
            attempt_id=attempt.id,
            assessment_id=assessment.id,
            title=assessment.title,
            description=assessment.description,
            language=assessment.language,
            difficulty=assessment.difficulty,
            duration_minutes=assessment.duration_minutes,
            mode=assessment.mode,
            started_at=started_at_out,
            expires_at=expires_at,
            time_remaining_seconds=remaining_seconds,
            status=attempt.status,
            score=attempt.score,
            total_points=attempt.total_points,
            completed_at=attempt.completed_at,
            challenges=challenges,
        )

    @staticmethod
    def get_session(
        db: Session,
        assessment_id: uuid.UUID,
        candidate: User,
    ) -> AssessmentSessionResponse:
        attempt = SubmissionRepository.get_attempt(db, assessment_id, candidate.id)
        if not attempt:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No assessment attempt found. Please start the assessment first.",
            )

        org_id = CandidateAssessmentService._get_candidate_organization_id(db, candidate)
        assessment = CandidateAssessmentService._get_published_assessment(db, assessment_id, org_id)
        now = datetime.now(timezone.utc)

        started_at = attempt.started_at
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        expires_at = started_at + timedelta(minutes=assessment.duration_minutes)

        if attempt.status == "in_progress" and now >= expires_at:
            attempt.status = "expired"
            attempt.completed_at = now
            db.commit()

        remaining_seconds = max(0, int((expires_at - now).total_seconds())) if attempt.status == "in_progress" else 0
        challenges = CandidateAssessmentService._load_candidate_challenges(db, assessment.id)

        return AssessmentSessionResponse(
            attempt_id=attempt.id,
            assessment_id=assessment.id,
            title=assessment.title,
            description=assessment.description,
            language=assessment.language,
            difficulty=assessment.difficulty,
            duration_minutes=assessment.duration_minutes,
            mode=assessment.mode,
            started_at=started_at,
            expires_at=expires_at,
            time_remaining_seconds=remaining_seconds,
            status=attempt.status,
            score=attempt.score,
            total_points=attempt.total_points,
            completed_at=attempt.completed_at,
            challenges=challenges,
        )

    @staticmethod
    def submit_challenge(
        db: Session,
        assessment_id: uuid.UUID,
        challenge_id: uuid.UUID,
        candidate: User,
        payload: SubmissionCreate,
    ) -> SubmissionResponse:
        attempt = SubmissionRepository.get_attempt(db, assessment_id, candidate.id)
        if not attempt:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Assessment attempt not found",
            )

        if attempt.status != "in_progress":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Cannot submit solution to an attempt that is {attempt.status}",
            )

        # Check time expiration
        assessment = attempt.assessment
        now = datetime.now(timezone.utc)
        started_at = attempt.started_at
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        expires_at = started_at + timedelta(minutes=assessment.duration_minutes)

        if now >= expires_at:
            attempt.status = "expired"
            attempt.completed_at = now
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Assessment time limit has expired",
            )

        # Verify challenge belongs to assessment
        challenge = (
            db.query(Challenge)
            .filter(
                Challenge.id == challenge_id,
                Challenge.assessment_id == assessment_id,
            )
            .first()
        )
        if not challenge:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Challenge not found for this assessment",
            )

        try:
            submission = EvaluationService.evaluate_submission(
                db=db,
                attempt=attempt,
                challenge=challenge,
                submitted_code=payload.submitted_code,
                language=payload.language,
                explicit_entry_function=payload.entry_function,
            )
        except WorkerUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Code execution service is currently unavailable. Docker engine must be running.",
            )

        return EvaluationService.mask_submission_for_candidate(submission, db)

    @staticmethod
    def finish_session(
        db: Session,
        assessment_id: uuid.UUID,
        candidate: User,
    ) -> AssessmentFinishResponse:
        attempt = SubmissionRepository.get_attempt(db, assessment_id, candidate.id)
        if not attempt:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Assessment attempt not found",
            )

        if attempt.status != "in_progress":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Assessment attempt is already {attempt.status}",
            )

        now = datetime.now(timezone.utc)
        attempt.status = "submitted"
        attempt.completed_at = now

        # Aggregate total score from submissions using Best Score per Challenge policy
        # Lock attempt row for update to ensure transaction safety
        locked_attempt = (
            db.query(AssessmentAttempt)
            .filter(AssessmentAttempt.id == attempt.id)
            .with_for_update()
            .first()
        )
        if not locked_attempt:
            locked_attempt = attempt

        all_subs = (
            db.query(Submission)
            .filter(Submission.attempt_id == locked_attempt.id)
            .all()
        )
        best_per_challenge: dict[uuid.UUID, int] = {}
        for s in all_subs:
            best_per_challenge[s.challenge_id] = max(
                best_per_challenge.get(s.challenge_id, 0),
                s.score,
            )
        calculated_score = sum(best_per_challenge.values())
        if calculated_score > locked_attempt.score:
            locked_attempt.score = calculated_score
        else:
            locked_attempt.score = max(locked_attempt.score, calculated_score)

        db.commit()
        db.refresh(locked_attempt)

        return AssessmentFinishResponse(
            attempt_id=locked_attempt.id,
            assessment_id=locked_attempt.assessment_id,
            status=locked_attempt.status,
            score=locked_attempt.score,
            total_points=locked_attempt.total_points,
            completed_at=locked_attempt.completed_at,
        )

    @staticmethod
    def list_recruiter_attempts(
        db: Session,
        assessment_id: uuid.UUID,
        organization_id: uuid.UUID,
    ) -> list[RecruiterAttemptSummary]:
        assessment = (
            db.query(Assessment)
            .filter(
                Assessment.id == assessment_id,
                Assessment.organization_id == organization_id,
            )
            .first()
        )
        if not assessment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Assessment not found",
            )

        attempts = SubmissionRepository.list_attempts_by_assessment(db, assessment_id)
        return [
            RecruiterAttemptSummary(
                id=a.id,
                candidate_id=a.candidate_id,
                candidate_name=a.candidate.full_name,
                candidate_email=a.candidate.email,
                status=a.status,
                score=a.score,
                total_points=a.total_points,
                started_at=a.started_at,
                completed_at=a.completed_at,
            )
            for a in attempts
        ]

    @staticmethod
    def get_recruiter_attempt_detail(
        db: Session,
        assessment_id: uuid.UUID,
        attempt_id: uuid.UUID,
        organization_id: uuid.UUID,
    ) -> RecruiterAttemptDetail:
        assessment = (
            db.query(Assessment)
            .filter(
                Assessment.id == assessment_id,
                Assessment.organization_id == organization_id,
            )
            .first()
        )
        if not assessment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Assessment not found",
            )

        attempt = (
            db.query(AssessmentAttempt)
            .options(
                selectinload(AssessmentAttempt.candidate),
                selectinload(AssessmentAttempt.submissions).selectinload(Submission.test_case_results),
            )
            .filter(
                AssessmentAttempt.id == attempt_id,
                AssessmentAttempt.assessment_id == assessment_id,
            )
            .first()
        )
        if not attempt:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Attempt not found",
            )

        # Directly query all test cases for this assessment's challenges
        challenge_ids = [
            cid for (cid,) in db.query(Challenge.id).filter(Challenge.assessment_id == assessment_id).all()
        ]
        all_test_cases: dict[uuid.UUID, TestCase] = {
            tc.id: tc
            for tc in db.query(TestCase).filter(TestCase.challenge_id.in_(challenge_ids)).all()
        }

        recruiter_submissions: list[RecruiterSubmissionDetail] = []
        for s in attempt.submissions:
            res_items: list[RecruiterTestCaseResultItem] = []
            for r in s.test_case_results:
                tc = all_test_cases.get(r.test_case_id)
                res_items.append(
                    RecruiterTestCaseResultItem(
                        test_case_id=r.test_case_id,
                        status=r.status,
                        points_awarded=r.points_awarded,
                        is_hidden=r.is_hidden,
                        execution_time_ms=r.execution_time_ms,
                        input=tc.input if tc else None,
                        expected_output=tc.expected_output if tc else None,
                        actual_output=r.actual_output,
                        error_message=r.error_message,
                    )
                )
            recruiter_submissions.append(
                RecruiterSubmissionDetail(
                    id=s.id,
                    attempt_id=s.attempt_id,
                    challenge_id=s.challenge_id,
                    language=s.language,
                    submitted_code=s.submitted_code,
                    status=s.status,
                    score=s.score,
                    passed_test_cases=s.passed_test_cases,
                    total_test_cases=s.total_test_cases,
                    runtime_ms=s.runtime_ms,
                    submitted_at=s.submitted_at,
                    test_case_results=res_items,
                )
            )

        return RecruiterAttemptDetail(
            id=attempt.id,
            assessment_id=attempt.assessment_id,
            candidate_id=attempt.candidate_id,
            candidate_name=attempt.candidate.full_name,
            candidate_email=attempt.candidate.email,
            status=attempt.status,
            score=attempt.score,
            total_points=attempt.total_points,
            started_at=attempt.started_at,
            completed_at=attempt.completed_at,
            submissions=recruiter_submissions,
        )
