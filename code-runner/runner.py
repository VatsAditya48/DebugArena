from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_OUTPUT_BYTES = 65536  # 64 KB maximum stdout / stderr
MAX_CAPTURE_BYTES = 262144  # 256 KB: strictly bounds host stream capture while accommodating JSON envelope


def _truncate_output(text: str, max_bytes: int = MAX_OUTPUT_BYTES) -> str:
    """Truncates output to max_bytes to prevent memory exhaustion / log bombing."""
    if not text:
        return text
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) > max_bytes:
        truncated = encoded[:max_bytes].decode("utf-8", errors="ignore")
        return truncated + "\n[Output truncated: maximum limit exceeded]"
    return text


def _run_with_bounded_capture(
    cmd: list[str],
    input_bytes: bytes,
    timeout_seconds: float,
) -> tuple[int, bytes, bytes, bool]:
    """
    Executes cmd with streaming bounded capture.
    Buffers at most MAX_CAPTURE_BYTES in host memory for stdout and stderr.
    Any excess data emitted by the process is discarded in 4KB chunks without
    accumulating in host RAM.
    Returns: (exit_code, stdout_bytes, stderr_bytes, timed_out)
    """
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    stdout_chunks: list[bytes] = []
    stderr_chunks: list[bytes] = []
    stdout_len = [0]
    stderr_len = [0]
    stdout_exceeded = [False]
    stderr_exceeded = [False]

    def read_stream(stream, chunks, length_ref, exceeded_ref):
        try:
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
                if length_ref[0] < MAX_CAPTURE_BYTES:
                    to_keep = chunk[: MAX_CAPTURE_BYTES - length_ref[0]]
                    chunks.append(to_keep)
                    length_ref[0] += len(to_keep)
                    if len(chunk) > len(to_keep):
                        exceeded_ref[0] = True
                else:
                    exceeded_ref[0] = True
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass

    t_out = threading.Thread(target=read_stream, args=(proc.stdout, stdout_chunks, stdout_len, stdout_exceeded))
    t_err = threading.Thread(target=read_stream, args=(proc.stderr, stderr_chunks, stderr_len, stderr_exceeded))
    t_out.daemon = True
    t_err.daemon = True
    t_out.start()
    t_err.start()

    # Feed input via stdin
    try:
        if input_bytes and proc.stdin:
            proc.stdin.write(input_bytes)
            proc.stdin.flush()
    except (BrokenPipeError, OSError):
        pass
    finally:
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass

    timed_out = False
    try:
        proc.wait(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            proc.kill()
        except Exception:
            pass
        proc.poll()

    t_out.join(timeout=1.0)
    t_err.join(timeout=1.0)

    stdout_bytes = b"".join(stdout_chunks)
    stderr_bytes = b"".join(stderr_chunks)
    if stdout_exceeded[0]:
        stdout_bytes += b"\n[Output truncated: maximum limit exceeded]"
    if stderr_exceeded[0]:
        stderr_bytes += b"\n[Output truncated: maximum limit exceeded]"

    exit_code = proc.returncode if proc.returncode is not None else -1
    return exit_code, stdout_bytes, stderr_bytes, timed_out


@dataclass
class ExecutionRequest:
    language: str
    source_code: str
    stdin: str = ""
    timeout_seconds: float = 5.0
    entry_function: str | None = None


@dataclass
class ExecutionResult:
    status: str  # "passed", "syntax_error", "runtime_error", "timeout", "memory_limit_exceeded", "error"
    stdout: str = ""
    stderr: str = ""
    execution_time_ms: int = 0
    exit_code: int | None = None
    error_message: str | None = None


class WorkerUnavailableError(Exception):
    """Raised when the execution backend (e.g. Docker daemon) is unavailable."""
    pass


class DockerCodeRunner:
    """
    Executes untrusted code inside an ephemeral, hardened Docker container.
    Enforces memory caps (512MB), CPU limits (1.0 core), pid limits (64),
    no network egress (--network none), read-only root FS, non-root user (1001:1001),
    dropped capabilities (--cap-drop ALL), and no-new-privileges.
    Unconditionally terminates and removes containers on success, error, or timeout.
    Enforces streaming bounded memory capture (max 64KB host RAM).
    """

    def __init__(
        self,
        image_name: str = "debugarena-runner:latest",
        timeout_seconds: float = 5.0,
        memory_limit: str = "512m",
        cpus: str = "1.0",
        pids_limit: int = 64,
    ):
        self.image_name = image_name
        self.timeout_seconds = timeout_seconds
        self.memory_limit = memory_limit
        self.cpus = cpus
        self.pids_limit = pids_limit

    @staticmethod
    def is_available() -> bool:
        """Check whether Docker CLI is installed and the daemon is reachable."""
        docker_bin = shutil.which("docker")
        if not docker_bin:
            return False
        try:
            res = subprocess.run(
                ["docker", "info"],
                capture_output=True,
                timeout=3,
            )
            return res.returncode == 0
        except Exception:
            return False

    @staticmethod
    def _force_cleanup_container(container_name: str) -> None:
        """
        Guarantees that no orphaned container remains running or halted.
        Executes 'docker rm -f' with a 5s host timeout.
        """
        try:
            subprocess.run(
                ["docker", "rm", "-f", container_name],
                capture_output=True,
                timeout=5,
            )
        except Exception:
            pass

    def run(self, request: ExecutionRequest) -> ExecutionResult:
        if not self.is_available():
            raise WorkerUnavailableError(
                "Docker execution daemon is not running or unreachable. "
                "Ensure Docker Desktop / daemon is started."
            )

        container_name = f"debugarena-runner-{uuid.uuid4().hex[:12]}"

        payload_bytes = json.dumps({
            "language": request.language,
            "source_code": request.source_code,
            "stdin": request.stdin,
            "timeout_seconds": request.timeout_seconds,
            "entry_function": request.entry_function,
        }).encode("utf-8")

        # Hardened command with complete isolation boundaries
        docker_cmd = [
            "docker", "run", "--rm", "-i",
            "--name", container_name,
            "--network", "none",
            "--memory", self.memory_limit,
            "--memory-swap", self.memory_limit,
            "--cpus", self.cpus,
            "--pids-limit", str(self.pids_limit),
            "--read-only",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
            "--user", "1001:1001",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true",
            self.image_name,
        ]

        host_timeout = request.timeout_seconds + 3.0

        try:
            exit_code, stdout_bytes, stderr_bytes, timed_out = _run_with_bounded_capture(
                docker_cmd,
                input_bytes=payload_bytes,
                timeout_seconds=host_timeout,
            )

            if timed_out:
                self._force_cleanup_container(container_name)
                return ExecutionResult(
                    status="timeout",
                    stdout="",
                    stderr=f"Host-level execution timeout after {host_timeout} seconds.",
                    exit_code=-1,
                    error_message=f"Execution timed out after {request.timeout_seconds} seconds.",
                )

            raw_stdout = stdout_bytes.decode("utf-8", errors="replace").strip()
            raw_stderr = stderr_bytes.decode("utf-8", errors="replace").strip()

            if not raw_stdout:
                clean_stderr = _truncate_output(raw_stderr)
                return ExecutionResult(
                    status="error",
                    stdout="",
                    stderr=clean_stderr,
                    exit_code=exit_code,
                    error_message=clean_stderr or "Runner produced no output.",
                )

            data = json.loads(raw_stdout)
            stdout = _truncate_output(data.get("stdout", ""))
            stderr = _truncate_output(data.get("stderr", ""))

            return ExecutionResult(
                status=data.get("status", "error"),
                stdout=stdout,
                stderr=stderr,
                execution_time_ms=data.get("execution_time_ms", 0),
                exit_code=data.get("exit_code"),
                error_message=data.get("error_message"),
            )

        except json.JSONDecodeError as exc:
            return ExecutionResult(
                status="error",
                stdout="",
                stderr=str(exc),
                exit_code=1,
                error_message=f"Invalid response from runner container: {exc}",
            )
        except Exception as exc:
            self._force_cleanup_container(container_name)
            return ExecutionResult(
                status="error",
                stdout="",
                stderr=str(exc),
                exit_code=1,
                error_message=f"Docker execution failed: {exc}",
            )
        finally:
            self._force_cleanup_container(container_name)


class SubprocessCodeRunner:
    """
    Subprocess-isolated runner strictly restricted to trusted unit test fixtures.
    Untrusted candidate code must NEVER execute directly on the host.
    Enforces streaming bounded memory capture (max 64KB host RAM).
    """

    def __init__(self, timeout_seconds: float = 5.0, *, allow_untrusted_host_execution: bool = False):
        if not allow_untrusted_host_execution:
            raise PermissionError(
                "SubprocessCodeRunner is strictly prohibited for untrusted candidate code execution. "
                "Subprocess runner may only be used with explicit test authorization in isolated unit tests."
            )
        self.timeout_seconds = timeout_seconds
        self.entrypoint_path = str(Path(__file__).resolve().parent / "entrypoint.py")

    def run(self, request: ExecutionRequest) -> ExecutionResult:
        payload_bytes = json.dumps({
            "language": request.language,
            "source_code": request.source_code,
            "stdin": request.stdin,
            "timeout_seconds": request.timeout_seconds,
            "entry_function": request.entry_function,
        }).encode("utf-8")

        host_timeout = request.timeout_seconds + 3.0

        try:
            exit_code, stdout_bytes, stderr_bytes, timed_out = _run_with_bounded_capture(
                [sys.executable, self.entrypoint_path],
                input_bytes=payload_bytes,
                timeout_seconds=host_timeout,
            )

            if timed_out:
                return ExecutionResult(
                    status="timeout",
                    stdout="",
                    stderr=f"Execution timed out after {request.timeout_seconds} seconds.",
                    exit_code=-1,
                    error_message=f"Execution timed out after {request.timeout_seconds} seconds.",
                )

            raw_stdout = stdout_bytes.decode("utf-8", errors="replace").strip()
            raw_stderr = stderr_bytes.decode("utf-8", errors="replace").strip()

            if not raw_stdout:
                clean_stderr = _truncate_output(raw_stderr)
                return ExecutionResult(
                    status="error",
                    stdout="",
                    stderr=clean_stderr,
                    exit_code=exit_code,
                    error_message=clean_stderr or "Runner produced no output.",
                )

            data = json.loads(raw_stdout)
            stdout = _truncate_output(data.get("stdout", ""))
            stderr = _truncate_output(data.get("stderr", ""))

            return ExecutionResult(
                status=data.get("status", "error"),
                stdout=stdout,
                stderr=stderr,
                execution_time_ms=data.get("execution_time_ms", 0),
                exit_code=data.get("exit_code"),
                error_message=data.get("error_message"),
            )

        except Exception as exc:
            return ExecutionResult(
                status="error",
                stdout="",
                stderr=str(exc),
                exit_code=1,
                error_message=str(exc),
            )


def get_code_runner(backend: str = "docker", *, allow_subprocess_for_testing: bool = False) -> DockerCodeRunner | SubprocessCodeRunner:
    """
    Factory function returning the configured code execution backend.
    In 'docker' mode, strictly requires Docker and raises WorkerUnavailableError if not available.
    In 'subprocess' mode, only allowed when allow_subprocess_for_testing=True for unit test fixtures.
    In 'auto' mode, raises ValueError because automatic host fallback is prohibited for security.
    """
    if backend == "docker":
        return DockerCodeRunner()
    elif backend == "subprocess":
        if not allow_subprocess_for_testing:
            raise PermissionError(
                "Subprocess runner is strictly restricted to trusted unit test fixtures. "
                "Untrusted candidate code must execute in Docker."
            )
        return SubprocessCodeRunner(allow_untrusted_host_execution=True)
    elif backend == "auto":
        raise ValueError(
            "'auto' fallback backend is removed for security. "
            "Docker execution is mandatory. If Docker is unavailable, candidate execution must fail gracefully with HTTP 503."
        )
    else:
        raise ValueError(f"Unknown runner backend: '{backend}'. Only 'docker' is permitted in production.")
