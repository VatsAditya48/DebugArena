from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DebugInteractionItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    request_index: int
    candidate_message: str
    ai_response: str | None
    created_at: datetime


class DebugSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    session_id: uuid.UUID
    challenge_id: uuid.UUID
    status: str
    ai_requests_used: int
    max_ai_requests: int
    ai_requests_remaining: int
    total_tokens_used: int
    max_total_tokens: int
    tokens_remaining: int
    max_output_tokens: int
    max_context_bytes: int
    interactions: list[DebugInteractionItem] = Field(default_factory=list)


class DebugAskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_message: str = Field(min_length=2, max_length=1000)
    code_context: str = Field(min_length=1, max_length=65536)
    error_context: str | None = Field(default=None, max_length=4096)

    @field_validator("candidate_message", "code_context")
    def strip_and_validate(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Field cannot be blank")
        return value


class DebugAskResponse(BaseModel):
    interaction_id: uuid.UUID
    request_index: int
    ai_response: str
    tokens_billed: int
    total_tokens_used: int
    tokens_remaining: int
    ai_requests_used: int
    ai_requests_remaining: int
    is_budget_exhausted: bool


class RecruiterDebugInteractionItem(BaseModel):
    id: str
    request_index: int
    request_status: str
    candidate_message: str
    code_context: str
    error_context: str | None
    ai_response: str | None
    raw_ai_response: str | None
    model_id: str | None
    prompt_version: str | None
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    duration_ms: int | None
    leakage_detected: bool
    idempotency_key: str | None
    created_at: str


class RecruiterDebugSessionItem(BaseModel):
    session_id: str
    challenge_id: str
    challenge_title: str
    status: str
    ai_requests_used: int
    total_tokens_used: int
    interactions: list[RecruiterDebugInteractionItem] = Field(default_factory=list)
