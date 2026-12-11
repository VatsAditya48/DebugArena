from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_user_role
from app.core.database import get_db
from app.models.user import User
from app.schemas.candidate_assessment import (
    AssessmentFinishResponse,
    AssessmentSessionResponse,
    CandidateAssessmentListItem,
    SubmissionCreate,
    SubmissionResponse,
)
from app.services.candidate_assessment import CandidateAssessmentService

router = APIRouter()


def require_candidate_role(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    role = get_user_role(current_user, db)
    if role != "candidate":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Candidate access required",
        )
    return current_user


@router.get(
    "/assessments",
    response_model=list[CandidateAssessmentListItem],
    summary="List published assessments and candidate attempt status",
)
def list_candidate_assessments(
    candidate: User = Depends(require_candidate_role),
    db: Session = Depends(get_db),
):
    return CandidateAssessmentService.list_available_assessments(db, candidate)


@router.post(
    "/assessments/{assessment_id}/start",
    response_model=AssessmentSessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Start or resume an assessment session",
)
def start_assessment_session(
    assessment_id: UUID,
    candidate: User = Depends(require_candidate_role),
    db: Session = Depends(get_db),
):
    return CandidateAssessmentService.start_or_resume_session(
        db, assessment_id, candidate
    )


@router.get(
    "/assessments/{assessment_id}/session",
    response_model=AssessmentSessionResponse,
    summary="Get current active assessment session status and challenges",
)
def get_assessment_session(
    assessment_id: UUID,
    candidate: User = Depends(require_candidate_role),
    db: Session = Depends(get_db),
):
    return CandidateAssessmentService.get_session(
        db, assessment_id, candidate
    )


@router.post(
    "/assessments/{assessment_id}/challenges/{challenge_id}/submit",
    response_model=SubmissionResponse,
    status_code=status.HTTP_200_OK,
    summary="Submit candidate solution for a challenge",
)
def submit_challenge_solution(
    assessment_id: UUID,
    challenge_id: UUID,
    payload: SubmissionCreate,
    candidate: User = Depends(require_candidate_role),
    db: Session = Depends(get_db),
):
    return CandidateAssessmentService.submit_challenge(
        db, assessment_id, challenge_id, candidate, payload
    )


@router.post(
    "/assessments/{assessment_id}/finish",
    response_model=AssessmentFinishResponse,
    status_code=status.HTTP_200_OK,
    summary="Finish and complete the assessment attempt",
)
def finish_assessment(
    assessment_id: UUID,
    candidate: User = Depends(require_candidate_role),
    db: Session = Depends(get_db),
):
    return CandidateAssessmentService.finish_session(
        db, assessment_id, candidate
    )
