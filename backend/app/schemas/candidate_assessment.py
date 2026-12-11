from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CandidateTestCaseItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    input: str
    expected_output: str
    points: int


class CandidateChallengeItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    description: str
    constraints: str | None
    starter_code: str | None
    order_index: int
    test_cases: list[CandidateTestCaseItem] = Field(default_factory=list)


class CandidateAssessmentListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    description: str | None
    language: str
    difficulty: str
    duration_minutes: int
    question_count: int
    challenges_count: int
    mode: Literal["standard", "guided_debugging"] = "standard"
    attempt_id: uuid.UUID | None = None
    attempt_status: Literal[
        "not_started", "in_progress", "submitted", "expired", "abandoned"
    ] = "not_started"
    score: int | None = None
    total_points: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None


class AssessmentSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    attempt_id: uuid.UUID
    assessment_id: uuid.UUID
    title: str
    description: str | None = None
    language: str
    difficulty: str
    duration_minutes: int
    mode: Literal["standard", "guided_debugging"] = "standard"
    started_at: datetime
    expires_at: datetime
    time_remaining_seconds: int
    status: str
    score: int = 0
    total_points: int = 0
    completed_at: datetime | None = None
    challenges: list[CandidateChallengeItem] = Field(default_factory=list)


class SubmissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    submitted_code: str = Field(min_length=1)
    language: str = Field(min_length=1, max_length=30)
    entry_function: str | None = Field(default=None, max_length=100)

    @field_validator("submitted_code", "language")
    def strip_strings(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Field cannot be blank")
        return value


class CandidateTestCaseResultItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    test_case_id: uuid.UUID
    status: str
    points_awarded: int
    is_hidden: bool
    execution_time_ms: int | None = None
    input: str | None = None
    expected_output: str | None = None
    actual_output: str | None = None
    error_message: str | None = None


class SubmissionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    attempt_id: uuid.UUID
    challenge_id: uuid.UUID
    language: str
    submitted_code: str
    status: str
    score: int
    passed_test_cases: int
    total_test_cases: int
    submitted_at: datetime
    test_case_results: list[CandidateTestCaseResultItem] = Field(default_factory=list)


class AssessmentFinishResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    attempt_id: uuid.UUID
    assessment_id: uuid.UUID
    status: str
    score: int
    total_points: int
    completed_at: datetime


class RecruiterAttemptSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    candidate_id: uuid.UUID
    candidate_name: str
    candidate_email: str
    status: str
    score: int
    total_points: int
    started_at: datetime
    completed_at: datetime | None


class RecruiterTestCaseResultItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    test_case_id: uuid.UUID
    status: str
    points_awarded: int
    is_hidden: bool
    execution_time_ms: int | None = None
    input: str | None = None
    expected_output: str | None = None
    actual_output: str | None = None
    error_message: str | None = None


class RecruiterSubmissionDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    attempt_id: uuid.UUID
    challenge_id: uuid.UUID
    language: str
    submitted_code: str
    status: str
    score: int
    passed_test_cases: int
    total_test_cases: int
    runtime_ms: int | None = None
    submitted_at: datetime
    test_case_results: list[RecruiterTestCaseResultItem] = Field(default_factory=list)


class RecruiterAttemptDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assessment_id: uuid.UUID
    candidate_id: uuid.UUID
    candidate_name: str
    candidate_email: str
    status: str
    score: int
    total_points: int
    started_at: datetime
    completed_at: datetime | None
    submissions: list[RecruiterSubmissionDetail] = Field(default_factory=list)
