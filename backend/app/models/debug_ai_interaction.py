from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.debug_session import DebugSession


class DebugAIInteraction(Base):
    __tablename__ = "debug_ai_interactions"

    __table_args__ = (
        CheckConstraint(
            "request_status IN ('pending', 'success', 'filtered_leakage', 'provider_error', 'upstream_timeout', 'settlement_failed', 'outcome_unknown')",
            name="ck_debug_interaction_status",
        ),
        CheckConstraint(
            "request_index >= 1",
            name="ck_debug_interaction_index_pos",
        ),
        CheckConstraint(
            "prompt_tokens >= 0",
            name="ck_debug_interaction_prompt_tokens",
        ),
        CheckConstraint(
            "completion_tokens >= 0",
            name="ck_debug_interaction_completion_tokens",
        ),
        CheckConstraint(
            "total_tokens >= 0",
            name="ck_debug_interaction_total_tokens",
        ),
        UniqueConstraint(
            "session_id",
            "request_index",
            name="uq_debug_interaction_session_index",
        ),
        Index(
            "ix_debug_interactions_session_idempotency",
            "session_id",
            "idempotency_key",
            unique=True,
        ),
        Index("ix_debug_interactions_session_id", "session_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("debug_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )

    request_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    request_status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
    )

    candidate_message: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    code_context: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    error_context: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # Sanitized response returned to the candidate
    ai_response: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # Raw, unfiltered provider response retained strictly for recruiter audit
    raw_ai_response: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    model_id: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    prompt_version: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    provider_request_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    prompt_tokens: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    completion_tokens: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    total_tokens: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    duration_ms: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    leakage_detected: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="false",
        nullable=False,
    )

    idempotency_key: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    session: Mapped["DebugSession"] = relationship(
        back_populates="interactions",
    )
