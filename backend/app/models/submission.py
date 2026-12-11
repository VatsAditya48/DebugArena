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
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.assessment_attempt import AssessmentAttempt
    from app.models.challenge import Challenge
    from app.models.test_case_result import TestCaseResult


class Submission(Base):
    __tablename__ = "submissions"

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'passed', 'failed', 'error', 'timeout')",
            name="ck_submission_status",
        ),
        CheckConstraint("score >= 0", name="ck_submission_score_non_negative"),
        CheckConstraint("passed_test_cases >= 0", name="ck_submission_passed_cases"),
        CheckConstraint("total_test_cases >= 0", name="ck_submission_total_cases"),
        Index("ix_submissions_attempt_id", "attempt_id"),
        Index("ix_submissions_challenge_id", "challenge_id"),
        Index("ix_submissions_status", "status"),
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

    submitted_code: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    language: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        server_default="pending",
        nullable=False,
    )

    score: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    passed_test_cases: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    total_test_cases: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    runtime_ms: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    memory_kb: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    attempt: Mapped["AssessmentAttempt"] = relationship(
        back_populates="submissions",
    )

    challenge: Mapped["Challenge"] = relationship()

    test_case_results: Mapped[list["TestCaseResult"]] = relationship(
        back_populates="submission",
        cascade="all, delete-orphan",
        order_by="TestCaseResult.created_at.asc()",
    )
