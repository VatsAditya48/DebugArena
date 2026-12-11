from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_user_role
from app.core.database import get_db
from app.models.user import User
from app.schemas.execution import RunCodeRequest, RunCodeResponse
from app.services.code_runner import CodeExecutionService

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


@router.post(
    "/assessments/{assessment_id}/challenges/{challenge_id}/run",
    response_model=RunCodeResponse,
    status_code=status.HTTP_200_OK,
    summary="Execute candidate solution against public sample test cases",
)
def run_challenge_code(
    assessment_id: UUID,
    challenge_id: UUID,
    payload: RunCodeRequest,
    candidate: User = Depends(require_candidate_role),
    db: Session = Depends(get_db),
):
    return CodeExecutionService.run_candidate_code(
        db, assessment_id, challenge_id, candidate, payload
    )
