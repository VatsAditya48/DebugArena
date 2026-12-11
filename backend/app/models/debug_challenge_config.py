from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.challenge import Challenge


class DebugChallengeConfig(Base):
    __tablename__ = "debug_challenge_configs"

    __table_args__ = (
        CheckConstraint(
            "max_ai_requests >= 1",
            name="ck_debug_config_max_requests",
        ),
        CheckConstraint(
            "max_total_tokens >= 100",
            name="ck_debug_config_max_tokens",
        ),
        CheckConstraint(
            "max_output_tokens >= 50",
            name="ck_debug_config_max_output_tokens",
        ),
        CheckConstraint(
            "max_context_bytes >= 1024",
            name="ck_debug_config_max_context_bytes",
        ),
    )

    challenge_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("challenges.id", ondelete="CASCADE"),
        primary_key=True,
    )

    bug_category: Mapped[str] = mapped_column(
        String(50),
        default="general",
        server_default="general",
        nullable=False,
    )

    # Recruiter-only ground-truth explanation of the bug.
    # SECURITY RULE: NEVER sent to candidate or Gemini prompt context.
    bug_description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    max_ai_requests: Mapped[int] = mapped_column(
        Integer,
        default=10,
        server_default="10",
        nullable=False,
    )

    max_total_tokens: Mapped[int] = mapped_column(
        Integer,
        default=2500,
        server_default="2500",
        nullable=False,
    )

    max_output_tokens: Mapped[int] = mapped_column(
        Integer,
        default=200,
        server_default="200",
        nullable=False,
    )

    max_context_bytes: Mapped[int] = mapped_column(
        Integer,
        default=8192,
        server_default="8192",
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

    challenge: Mapped["Challenge"] = relationship(
        back_populates="debug_config",
    )
