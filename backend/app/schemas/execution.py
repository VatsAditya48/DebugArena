from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SUPPORTED_LANGUAGES = {"python", "python3", "javascript", "node", "nodejs"}


class RunCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: str
    source_code: str = Field(min_length=1, max_length=65536)
    custom_input: str | None = Field(default=None, max_length=32768)
    entry_function: str | None = Field(default=None, max_length=100)

    @field_validator("language")
    @classmethod
    def validate_language(cls, value: str) -> str:
        norm = value.strip().lower()
        if norm not in SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Unsupported language '{value}'. Supported: Python, JavaScript"
            )
        return norm

    @field_validator("source_code")
    @classmethod
    def check_non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_code cannot be blank")
        return value


class TestCaseExecutionResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    test_case_id: uuid.UUID | None = None
    input: str
    expected_output: str | None = None
    actual_output: str = ""
    passed: bool
    status: str
    execution_time_ms: int = 0
    stderr: str | None = None
    error_message: str | None = None


class RunCodeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    challenge_id: uuid.UUID
    language: str
    status: str
    total_cases: int
    passed_cases: int
    results: list[TestCaseExecutionResult]
    overall_execution_time_ms: int
