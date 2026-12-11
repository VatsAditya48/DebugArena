from __future__ import annotations

import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.assessment_attempt import AssessmentAttempt
from app.models.challenge import Challenge
from app.models.submission import Submission
from app.models.test_case import TestCase
from app.models.test_case_result import TestCaseResult
from app.schemas.candidate_assessment import (
    CandidateTestCaseResultItem,
    SubmissionResponse,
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


def normalize_output(text: str | None) -> str:
    """
    Deterministic output normalization policy:
    1. Replaces Windows (CRLF) and legacy Mac (CR) line endings with LF ('\n').
    2. Strips leading and trailing empty lines from the overall output.
    3. Strictly preserves all leading and trailing whitespace within non-empty lines
       (e.g., indentation, columnar spacing, trailing spaces).
    4. Preserves internal empty lines between output blocks.
    Ensures consistent platform/runtime comparisons without corrupting formatted output.
    """
    if text is None:
        return ""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    while lines and lines[0] == "":
        lines.pop(0)
    return "\n".join(lines)


def detect_entry_function(
    challenge: Challenge,
    submitted_code: str,
    explicit_entry: str | None = None,
) -> str | None:
    """
    Infers the target entry function for LeetCode-style function signatures.
    Checks explicit parameter, challenge starter code, or top-level function definitions.
    Returns None for CLI / competitive-programming scripts reading stdin directly.
    """
    if explicit_entry and explicit_entry.strip():
        return explicit_entry.strip()

    # If submitted code explicitly reads standard input, treat as direct script
    if (
        "sys.stdin" in submitted_code
        or "readline" in submitted_code
        or "input(" in submitted_code
        or "readFileSync" in submitted_code
        or "process.stdin" in submitted_code
    ):
        return None

    # Check starter_code first
    if challenge.starter_code:
        py_match = re.search(r"def\s+([a-zA-Z0-9_]+)\s*\(", challenge.starter_code)
        if py_match:
            return py_match.group(1)
        js_match = re.search(r"(?:async\s+)?function\s+([a-zA-Z0-9_]+)\s*\(", challenge.starter_code)
        if js_match:
            return js_match.group(1)

    # Inspect submitted code for top-level function definition
    py_match = re.search(r"^def\s+([a-zA-Z0-9_]+)\s*\(", submitted_code, re.MULTILINE)
    if py_match:
        return py_match.group(1)
    js_fn_match = re.search(r"^(?:async\s+)?function\s+([a-zA-Z0-9_]+)\s*\(", submitted_code, re.MULTILINE)
    if js_fn_match:
        return js_fn_match.group(1)
    js_assign_match = re.search(
        r"^(?:const|let|var)\s+([a-zA-Z0-9_]+)\s*=\s*(?:async\s+)?(?:function|\([^)]*\)\s*=>|[a-zA-Z0-9_]+\s*=>)",
        submitted_code,
        re.MULTILINE,
    )
    if js_assign_match:
        return js_assign_match.group(1)

    return None


class EvaluationService:
    """
    Deterministic evaluation engine executing candidate submissions against
    both public and hidden test cases using isolated container execution.
    """

    @staticmethod
    def evaluate_test_case(
        runner: Any,
        language: str,
        source_code: str,
        test_case: TestCase,
        entry_function: str | None = None,
    ) -> TestCaseResult:
        """
        Executes a single test case in an isolated runner environment,
        normalizes the output, and scores the result against expected output.
        """
        req = ExecutionRequest(
            language=language,
            source_code=source_code,
            stdin=test_case.input,
            timeout_seconds=settings.code_runner_timeout_seconds,
            entry_function=entry_function,
        )

        try:
            exec_res = runner.run(req)
        except WorkerUnavailableError:
            raise
        except Exception as exc:
            # Defensive guard: runner unexpected error for this test case
            exec_res = ExecutionResult(
                status="error",
                stdout="",
                stderr=str(exc),
                exit_code=1,
                error_message=f"Runner execution exception: {exc}",
            )

        actual_norm = normalize_output(exec_res.stdout)
        expected_norm = normalize_output(test_case.expected_output)

        if exec_res.status == "passed":
            if actual_norm == expected_norm:
                tc_status = "passed"
                points_awarded = test_case.points
            else:
                tc_status = "failed"
                points_awarded = 0
        elif exec_res.status == "timeout":
            tc_status = "timeout"
            points_awarded = 0
        else:
            # syntax_error, runtime_error, memory_limit_exceeded, error
            tc_status = "error"
            points_awarded = 0

        return TestCaseResult(
            test_case_id=test_case.id,
            status=tc_status,
            actual_output=exec_res.stdout,
            error_message=exec_res.error_message or (exec_res.stderr if tc_status == "error" else None),
            execution_time_ms=exec_res.execution_time_ms,
            is_hidden=test_case.is_hidden,
            points_awarded=points_awarded,
        )

    @staticmethod
    def evaluate_submission(
        db: Session,
        attempt: AssessmentAttempt,
        challenge: Challenge,
        submitted_code: str,
        language: str,
        explicit_entry_function: str | None = None,
    ) -> Submission:
        """
        Evaluates a candidate submission against all public and hidden test cases:
        1. Loads authorized test cases.
        2. Executes each test case deterministically.
        3. Persists individual TestCaseResult records.
        4. Calculates weighted points and overall status.
        5. Updates the attempt aggregate score using the Best Score per Challenge policy.
        """
        # Load all test cases (both public and hidden)
        test_cases = (
            db.query(TestCase)
            .filter(TestCase.challenge_id == challenge.id)
            .order_by(TestCase.id.asc())
            .all()
        )

        entry_function = detect_entry_function(challenge, submitted_code, explicit_entry_function)
        runner = get_code_runner(settings.code_runner_backend)

        results: list[TestCaseResult] = []
        syntax_error_detected: str | None = None

        for idx, tc in enumerate(test_cases):
            if syntax_error_detected is not None:
                # If syntax error was confirmed on test case 0, remaining test cases fail immediately
                result = TestCaseResult(
                    test_case_id=tc.id,
                    status="error",
                    actual_output="",
                    error_message=syntax_error_detected,
                    execution_time_ms=0,
                    is_hidden=tc.is_hidden,
                    points_awarded=0,
                )
                results.append(result)
                continue

            try:
                result = EvaluationService.evaluate_test_case(
                    runner=runner,
                    language=language,
                    source_code=submitted_code,
                    test_case=tc,
                    entry_function=entry_function,
                )
            except WorkerUnavailableError:
                raise
            except Exception as exc:
                # Prevent one test case failure from aborting remaining evaluation
                result = TestCaseResult(
                    test_case_id=tc.id,
                    status="error",
                    actual_output="",
                    error_message=f"Evaluation failed on test case: {exc}",
                    execution_time_ms=0,
                    is_hidden=tc.is_hidden,
                    points_awarded=0,
                )

            # Check if this was a syntax error
            if idx == 0 and result.status == "error" and ("syntax" in (result.error_message or "").lower() or "SyntaxError" in (result.error_message or "")):
                syntax_error_detected = result.error_message

            results.append(result)

        total_cases = len(results)
        passed_cases = sum(1 for r in results if r.status == "passed")
        total_score = sum(r.points_awarded for r in results)
        total_runtime = sum(r.execution_time_ms or 0 for r in results)

        # Determine overall submission status
        if passed_cases == total_cases and total_cases > 0:
            overall_status = "passed"
        elif total_cases == 0:
            overall_status = "passed"
        elif passed_cases == 0 and any(r.status == "timeout" for r in results):
            overall_status = "timeout"
        elif passed_cases == 0 and any(r.status == "error" for r in results):
            overall_status = "error"
        else:
            overall_status = "failed"

        now = datetime.now(timezone.utc)

        # Persist submission record (preserving full historical progression)
        submission = Submission(
            attempt_id=attempt.id,
            challenge_id=challenge.id,
            submitted_code=submitted_code,
            language=language,
            status=overall_status,
            score=total_score,
            passed_test_cases=passed_cases,
            total_test_cases=total_cases,
            runtime_ms=total_runtime,
            submitted_at=now,
        )
        db.add(submission)
        db.flush()

        # Link and persist all test case results
        for r in results:
            r.submission_id = submission.id
            db.add(r)
        db.flush()

        # Recalculate AssessmentAttempt score using Best Score per Challenge policy
        # Row-level lock on the attempt row to guarantee atomic, serializable recalculation across concurrent submissions
        locked_attempt = (
            db.query(AssessmentAttempt)
            .filter(AssessmentAttempt.id == attempt.id)
            .with_for_update()
            .first()
        )
        if not locked_attempt:
            locked_attempt = attempt

        all_attempt_submissions = (
            db.query(Submission)
            .filter(Submission.attempt_id == locked_attempt.id)
            .all()
        )
        best_per_challenge: dict[uuid.UUID, int] = {}
        for sub in all_attempt_submissions:
            ch_id = sub.challenge_id
            best_per_challenge[ch_id] = max(
                best_per_challenge.get(ch_id, 0),
                sub.score,
            )

        new_total_score = sum(best_per_challenge.values())

        # Monotonic score guard: Never overwrite higher attempt score with lower score
        if new_total_score > locked_attempt.score:
            locked_attempt.score = new_total_score
        else:
            locked_attempt.score = max(locked_attempt.score, new_total_score)

        locked_attempt.updated_at = now
        db.commit()
        db.refresh(submission)
        db.refresh(locked_attempt)

        return submission

    @staticmethod
    def mask_submission_for_candidate(
        submission: Submission,
        db: Session,
    ) -> SubmissionResponse:
        """
        Builds a candidate-safe SubmissionResponse.
        Hidden test cases are strictly excluded from per-test candidate responses
        (zero exposure of pass/fail, points, inputs, outputs, or error traces).
        Only public test case verification results are returned to the candidate.
        Full per-test details for hidden tests are retained exclusively for recruiter-side access.
        """
        # Load test cases to populate public inputs and expected outputs
        tc_map: dict[uuid.UUID, TestCase] = {
            tc.id: tc
            for tc in db.query(TestCase).filter(
                TestCase.challenge_id == submission.challenge_id
            ).all()
        }

        candidate_results: list[CandidateTestCaseResultItem] = []
        for r in submission.test_case_results:
            orig_tc = tc_map.get(r.test_case_id)
            is_hidden = r.is_hidden or (orig_tc.is_hidden if orig_tc else False)

            if is_hidden:
                # Security Mandate: Candidate responses must not expose individual
                # hidden-test pass/fail results, points awarded, inputs, expected outputs,
                # actual outputs, or error messages.
                continue

            # Public test cases display sample verification details
            candidate_results.append(
                CandidateTestCaseResultItem(
                    test_case_id=r.test_case_id,
                    status=r.status,
                    points_awarded=r.points_awarded,
                    is_hidden=False,
                    execution_time_ms=r.execution_time_ms,
                    input=orig_tc.input if orig_tc else None,
                    expected_output=orig_tc.expected_output if orig_tc else None,
                    actual_output=r.actual_output,
                    error_message=r.error_message,
                )
            )

        return SubmissionResponse(
            id=submission.id,
            attempt_id=submission.attempt_id,
            challenge_id=submission.challenge_id,
            language=submission.language,
            submitted_code=submission.submitted_code,
            status=submission.status,
            score=submission.score,
            passed_test_cases=submission.passed_test_cases,
            total_test_cases=submission.total_test_cases,
            submitted_at=submission.submitted_at,
            test_case_results=candidate_results,
        )
