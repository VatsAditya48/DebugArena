from __future__ import annotations

import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.challenge import Challenge
from app.models.test_case import TestCase
from app.models.user import User
from app.repositories.submission import SubmissionRepository
from app.schemas.execution import (
    RunCodeRequest,
    RunCodeResponse,
    TestCaseExecutionResult,
)

# Ensure code-runner directory is available for import
CODE_RUNNER_DIR = Path(__file__).resolve().parents[3] / "code-runner"
if str(CODE_RUNNER_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_RUNNER_DIR))

from runner import (
    ExecutionRequest,
    ExecutionResult,
    WorkerUnavailableError,
    get_code_runner,
)


class CodeExecutionService:

    @staticmethod
    def run_candidate_code(
        db: Session,
        assessment_id: uuid.UUID,
        challenge_id: uuid.UUID,
        candidate: User,
        payload: RunCodeRequest,
    ) -> RunCodeResponse:
        attempt = SubmissionRepository.get_attempt(db, assessment_id, candidate.id)
        if not attempt:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No assessment attempt found. Please start the assessment first.",
            )

        if attempt.status != "in_progress":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Cannot execute code on an attempt that is {attempt.status}",
            )

        # Check time expiration
        now = datetime.now(timezone.utc)
        started_at = attempt.started_at
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        expires_at = started_at + timedelta(minutes=attempt.assessment.duration_minutes)

        if now >= expires_at:
            attempt.status = "expired"
            attempt.completed_at = now
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Assessment time limit has expired",
            )

        # Verify challenge belongs to assessment
        challenge = (
            db.query(Challenge)
            .filter(
                Challenge.id == challenge_id,
                Challenge.assessment_id == assessment_id,
            )
            .first()
        )
        if not challenge:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Challenge not found for this assessment",
            )

        # Fetch only PUBLIC test cases (strictly no hidden test cases exposed)
        public_test_cases = (
            db.query(TestCase)
            .filter(
                TestCase.challenge_id == challenge_id,
                TestCase.is_hidden.is_(False),
            )
            .order_by(TestCase.id.asc())
            .all()
        )

        try:
            runner = get_code_runner(settings.code_runner_backend)
        except (WorkerUnavailableError, PermissionError) as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Code execution service is currently unavailable. Docker engine must be running.",
            )

        from app.services.evaluation import detect_entry_function
        entry_function = detect_entry_function(challenge, payload.source_code, payload.entry_function)

        results: list[TestCaseExecutionResult] = []

        if payload.custom_input is not None:
            # Candidate provided custom input to test their code
            exec_req = ExecutionRequest(
                language=payload.language,
                source_code=payload.source_code,
                stdin=payload.custom_input,
                timeout_seconds=settings.code_runner_timeout_seconds,
                entry_function=entry_function,
            )
            try:
                raw_res = runner.run(exec_req)
            except WorkerUnavailableError:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Code execution service is currently unavailable. Docker engine must be running.",
                )

            passed = (raw_res.status == "passed")
            results.append(
                TestCaseExecutionResult(
                    test_case_id=None,
                    input=payload.custom_input,
                    expected_output=None,
                    actual_output=raw_res.stdout,
                    passed=passed,
                    status=raw_res.status,
                    execution_time_ms=raw_res.execution_time_ms,
                    stderr=raw_res.stderr or None,
                    error_message=raw_res.error_message,
                )
            )
        else:
            # Run against all public sample test cases
            for tc in public_test_cases:
                exec_req = ExecutionRequest(
                    language=payload.language,
                    source_code=payload.source_code,
                    stdin=tc.input,
                    timeout_seconds=settings.code_runner_timeout_seconds,
                    entry_function=entry_function,
                )
                try:
                    raw_res = runner.run(exec_req)
                except WorkerUnavailableError:
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Code execution service is currently unavailable. Docker engine must be running.",
                    )

                # Output comparison: strip trailing whitespace/newlines
                actual = raw_res.stdout.rstrip()
                expected = tc.expected_output.rstrip()
                passed = (raw_res.status == "passed" and actual == expected)

                final_status = "passed" if passed else (
                    raw_res.status if raw_res.status != "passed" else "failed"
                )

                results.append(
                    TestCaseExecutionResult(
                        test_case_id=tc.id,
                        input=tc.input,
                        expected_output=tc.expected_output,
                        actual_output=raw_res.stdout,
                        passed=passed,
                        status=final_status,
                        execution_time_ms=raw_res.execution_time_ms,
                        stderr=raw_res.stderr or None,
                        error_message=raw_res.error_message,
                    )
                )

                # Stop early if syntax error was encountered
                if raw_res.status == "syntax_error":
                    break

        total_cases = len(results)
        passed_cases = sum(1 for r in results if r.passed)
        overall_time = sum(r.execution_time_ms for r in results)

        if any(r.status == "syntax_error" for r in results):
            overall_status = "syntax_error"
        elif any(r.status == "timeout" for r in results):
            overall_status = "timeout"
        elif any(r.status == "runtime_error" for r in results):
            overall_status = "runtime_error"
        elif any(r.status == "memory_limit_exceeded" for r in results):
            overall_status = "memory_limit_exceeded"
        elif any(r.status == "error" for r in results):
            overall_status = "error"
        elif passed_cases == total_cases and total_cases > 0:
            overall_status = "passed"
        else:
            overall_status = "failed"

        return RunCodeResponse(
            challenge_id=challenge_id,
            language=payload.language,
            status=overall_status,
            total_cases=total_cases,
            passed_cases=passed_cases,
            results=results,
            overall_execution_time_ms=overall_time,
        )
