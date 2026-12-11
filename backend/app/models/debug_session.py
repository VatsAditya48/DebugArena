from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.assessment_attempt import AssessmentAttempt
    from app.models.challenge import Challenge
    from app.models.debug_ai_interaction import DebugAIInteraction
    from app.models.user import User


class DebugSession(Base):
    __tablename__ = "debug_sessions"

    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'budget_exhausted', 'abandoned', 'completed')",
            name="ck_debug_session_status",
        ),
        CheckConstraint(
            "ai_requests_used >= 0",
            name="ck_debug_session_ai_requests",
        ),
        CheckConstraint(
            "in_flight_requests >= 0 AND in_flight_requests <= 1",
            name="ck_debug_session_in_flight",
        ),
        CheckConstraint(
            "budget_reserved_tokens >= 0",
            name="ck_debug_session_reserved_tokens",
        ),
        CheckConstraint(
            "total_tokens_used >= 0",
            name="ck_debug_session_total_tokens",
        ),
        UniqueConstraint(
            "attempt_id",
            "challenge_id",
            name="uq_debug_session_attempt_challenge",
        ),
        Index("ix_debug_sessions_attempt_id", "attempt_id"),
        Index("ix_debug_sessions_challenge_id", "challenge_id"),
        Index("ix_debug_sessions_candidate_id", "candidate_id"),
        Index("ix_debug_sessions_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("assessment_attempts.id", ondelete="CASCADE"),
        nullable=False,
    )

    challenge_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("challenges.id", ondelete="CASCADE"),
        nullable=False,
    )

    candidate_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        default="active",
        server_default="active",
        nullable=False,
    )

    ai_requests_used: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    # Concurrency control: exactly 0 or 1 request in-flight per session
    in_flight_requests: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    # Pre-flight token reservation amount currently held
    budget_reserved_tokens: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    prompt_tokens_used: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    completion_tokens_used: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    total_tokens_used: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    attempt: Mapped["AssessmentAttempt"] = relationship(
        back_populates="debug_sessions",
    )

    challenge: Mapped["Challenge"] = relationship()

    candidate: Mapped["User"] = relationship()

    interactions: Mapped[list["DebugAIInteraction"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="DebugAIInteraction.request_index",
    )
