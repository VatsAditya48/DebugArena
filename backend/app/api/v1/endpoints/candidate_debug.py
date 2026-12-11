from __future__ import annotations

import uuid
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_user_role
from app.core.config import settings
from app.core.database import get_db
from app.models.user import User
from app.schemas.debug_session import (
    DebugAskRequest,
    DebugAskResponse,
    DebugInteractionItem,
    DebugSessionResponse,
)
from app.services.debug_assistant import DebugAssistantService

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
    "/assessments/{assessment_id}/challenges/{challenge_id}/debug/start",
    response_model=DebugSessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Initialize or resume a Guided AI Debugging session for a challenge",
)
def start_debug_session(
    assessment_id: UUID,
    challenge_id: UUID,
    candidate: User = Depends(require_candidate_role),
    db: Session = Depends(get_db),
):
    session = DebugAssistantService.start_session(db, assessment_id, challenge_id, candidate)
    config = session.challenge.debug_config if session.challenge else None
    max_requests = config.max_ai_requests if config else settings.debug_default_max_ai_requests
    max_tokens = config.max_total_tokens if config else settings.debug_default_max_total_tokens
    max_output = config.max_output_tokens if config else settings.debug_default_max_output_tokens
    max_context = config.max_context_bytes if config else settings.debug_default_max_context_bytes

    return DebugSessionResponse(
        session_id=session.id,
        challenge_id=session.challenge_id,
        status=session.status,
        ai_requests_used=session.ai_requests_used,
        max_ai_requests=max_requests,
        ai_requests_remaining=max(0, max_requests - session.ai_requests_used),
        total_tokens_used=session.total_tokens_used,
        max_total_tokens=max_tokens,
        tokens_remaining=max(0, max_tokens - session.total_tokens_used),
        max_output_tokens=max_output,
        max_context_bytes=max_context,
        interactions=[
            DebugInteractionItem(
                id=i.id,
                request_index=i.request_index,
                candidate_message=i.candidate_message,
                ai_response=i.ai_response,
                created_at=i.created_at,
            )
            for i in session.interactions
            if i.request_status in ("success", "filtered_leakage")
        ],
    )


@router.get(
    "/assessments/{assessment_id}/challenges/{challenge_id}/debug",
    response_model=DebugSessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve current state and interaction history for a debugging session (read-only)",
)
def get_debug_session(
    assessment_id: UUID,
    challenge_id: UUID,
    candidate: User = Depends(require_candidate_role),
    db: Session = Depends(get_db),
):
    session, config = DebugAssistantService.get_session(db, assessment_id, challenge_id, candidate)
    max_requests = config.max_ai_requests if config else settings.debug_default_max_ai_requests
    max_tokens = config.max_total_tokens if config else settings.debug_default_max_total_tokens
    max_output = config.max_output_tokens if config else settings.debug_default_max_output_tokens
    max_context = config.max_context_bytes if config else settings.debug_default_max_context_bytes

    return DebugSessionResponse(
        session_id=session.id,
        challenge_id=session.challenge_id,
        status=session.status,
        ai_requests_used=session.ai_requests_used,
        max_ai_requests=max_requests,
        ai_requests_remaining=max(0, max_requests - session.ai_requests_used),
        total_tokens_used=session.total_tokens_used,
        max_total_tokens=max_tokens,
        tokens_remaining=max(0, max_tokens - session.total_tokens_used),
        max_output_tokens=max_output,
        max_context_bytes=max_context,
        interactions=[
            DebugInteractionItem(
                id=i.id,
                request_index=i.request_index,
                candidate_message=i.candidate_message,
                ai_response=i.ai_response,
                created_at=i.created_at,
            )
            for i in session.interactions
            if i.request_status in ("success", "filtered_leakage")
        ],
    )


@router.post(
    "/assessments/{assessment_id}/challenges/{challenge_id}/debug/ask",
    response_model=DebugAskResponse,
    status_code=status.HTTP_200_OK,
    summary="Submit a debugging inquiry to Gemini AI coach with server-side token accounting",
)
async def ask_debug_question(
    assessment_id: UUID,
    challenge_id: UUID,
    payload: DebugAskRequest,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    candidate: User = Depends(require_candidate_role),
    db: Session = Depends(get_db),
):
    # Normalize idempotency key (trim, empty/blank to None, validate max length)
    clean_idempotency_key = idempotency_key.strip() if idempotency_key and idempotency_key.strip() else None
    if clean_idempotency_key and len(clean_idempotency_key) > 64:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Idempotency-Key cannot exceed 64 characters",
        )

    result = await DebugAssistantService.ask_question(
        db=db,
        assessment_id=assessment_id,
        challenge_id=challenge_id,
        candidate=candidate,
        candidate_message=payload.candidate_message,
        code_context=payload.code_context,
        error_context=payload.error_context,
        idempotency_key=clean_idempotency_key,
    )

    return DebugAskResponse(
        interaction_id=uuid.UUID(result["interaction_id"]),
        request_index=result["request_index"],
        ai_response=result["ai_response"],
        tokens_billed=result["tokens_billed"],
        total_tokens_used=result["total_tokens_used"],
        tokens_remaining=result["tokens_remaining"],
        ai_requests_used=result["ai_requests_used"],
        ai_requests_remaining=result["ai_requests_remaining"],
        is_budget_exhausted=result["is_budget_exhausted"],
    )
