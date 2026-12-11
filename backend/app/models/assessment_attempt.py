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
    from app.models.assessment import Assessment
    from app.models.submission import Submission
    from app.models.user import User


class AssessmentAttempt(Base):
    __tablename__ = "assessment_attempts"

    __table_args__ = (
        CheckConstraint(
            "status IN ('in_progress', 'submitted', 'expired', 'abandoned')",
            name="ck_attempt_status",
        ),
        CheckConstraint("score >= 0", name="ck_attempt_score_non_negative"),
        UniqueConstraint(
            "assessment_id",
            "candidate_id",
            name="uq_candidate_assessment_attempt",
        ),
        Index("ix_attempts_assessment_id", "assessment_id"),
        Index("ix_attempts_candidate_id", "candidate_id"),
        Index("ix_attempts_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("assessments.id", ondelete="CASCADE"),
        nullable=False,
    )

    candidate_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default="in_progress",
        server_default="in_progress",
        nullable=False,
    )

    score: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    total_points: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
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

    assessment: Mapped["Assessment"] = relationship(
        back_populates="attempts",
    )

    candidate: Mapped["User"] = relationship(
        back_populates="assessment_attempts",
    )

    submissions: Mapped[list["Submission"]] = relationship(
        back_populates="attempt",
        cascade="all, delete-orphan",
        order_by="Submission.submitted_at.desc()",
    )

    debug_sessions: Mapped[list["DebugSession"]] = relationship(
        "DebugSession",
        back_populates="attempt",
        cascade="all, delete-orphan",
    )
