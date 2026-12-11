import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest

CODE_RUNNER_DIR = Path(__file__).resolve().parents[2] / "code-runner"
if str(CODE_RUNNER_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_RUNNER_DIR))

from runner import (
    MAX_OUTPUT_BYTES,
    DockerCodeRunner,
    ExecutionRequest,
    ExecutionResult,
    SubprocessCodeRunner,
    WorkerUnavailableError,
    get_code_runner,
)


@pytest.fixture
def runner():
    """Isolated subprocess runner authorized strictly for trusted unit test fixtures."""
    return SubprocessCodeRunner(timeout_seconds=2.0, allow_untrusted_host_execution=True)


def test_subprocess_runner_prohibits_untrusted_instantiation():
    """Attempting to instantiate SubprocessCodeRunner without test authorization must fail."""
    with pytest.raises(PermissionError) as exc_info:
        SubprocessCodeRunner()
    assert "strictly prohibited" in str(exc_info.value).lower()


def test_get_code_runner_auto_disabled():
    """'auto' backend must raise ValueError because silent fallback is prohibited."""
    with pytest.raises(ValueError) as exc_info:
        get_code_runner("auto")
    assert "removed for security" in str(exc_info.value).lower()


def test_get_code_runner_subprocess_requires_testing_flag():
    """Requesting 'subprocess' without allow_subprocess_for_testing=True must raise PermissionError."""
    with pytest.raises(PermissionError):
        get_code_runner("subprocess")

    test_runner = get_code_runner("subprocess", allow_subprocess_for_testing=True)
    assert isinstance(test_runner, SubprocessCodeRunner)


def test_valid_python_execution(runner):
    req = ExecutionRequest(
        language="python",
        source_code="import sys\nprint('hello from python')",
    )
    res = runner.run(req)
    assert res.status == "passed"
    assert "hello from python" in res.stdout
    assert res.exit_code == 0
    assert res.execution_time_ms >= 0


def test_valid_javascript_execution(runner):
    req = ExecutionRequest(
        language="javascript",
        source_code="console.log(JSON.stringify({ calculated: 40 + 2 }));",
    )
    res = runner.run(req)
    assert res.status == "passed"
    assert '{"calculated":42}' in res.stdout
    assert res.exit_code == 0


def test_python_with_stdin_input(runner):
    req = ExecutionRequest(
        language="python",
        source_code="import sys\nval = sys.stdin.read().strip()\nprint(f'ECHO: {val}')",
        stdin="sample test input 123",
    )
    res = runner.run(req)
    assert res.status == "passed"
    assert "ECHO: sample test input 123" in res.stdout


def test_python_syntax_error(runner):
    req = ExecutionRequest(
        language="python",
        source_code="def broken_function(\n    print('missing paren'",
    )
    res = runner.run(req)
    assert res.status == "syntax_error"
    assert res.exit_code == 1
    assert "SyntaxError" in (res.error_message or res.stderr)


def test_javascript_syntax_error(runner):
    req = ExecutionRequest(
        language="javascript",
        source_code="const bad = { ;",
    )
    res = runner.run(req)
    assert res.status == "syntax_error"
    assert res.exit_code == 1


def test_python_runtime_exception(runner):
    req = ExecutionRequest(
        language="python",
        source_code="def do_div():\n    return 10 / 0\ndo_div()",
    )
    res = runner.run(req)
    assert res.status == "runtime_error"
    assert res.exit_code != 0
    assert "ZeroDivisionError" in (res.error_message or res.stderr)


def test_javascript_runtime_exception(runner):
    req = ExecutionRequest(
        language="javascript",
        source_code="throw new Error('Fatal candidate error');",
    )
    res = runner.run(req)
    assert res.status == "runtime_error"
    assert "Fatal candidate error" in (res.error_message or res.stderr)


def test_execution_timeout_infinite_loop(runner):
    req = ExecutionRequest(
        language="python",
        source_code="while True:\n    pass",
        timeout_seconds=1.0,
    )
    res = runner.run(req)
    assert res.status == "timeout"
    assert "timed out" in res.error_message.lower()


def test_unsupported_language(runner):
    req = ExecutionRequest(
        language="fortran",
        source_code="PROGRAM HELLO\nPRINT *, 'HELLO'\nEND PROGRAM",
    )
    res = runner.run(req)
    assert res.status == "error"
    assert "not supported" in res.error_message.lower()


def test_output_truncation_large_stdout(runner):
    """Programs emitting massive stdout must have output truncated to 64KB."""
    req = ExecutionRequest(
        language="python",
        source_code="print('A' * 100000)",
    )
    res = runner.run(req)
    assert res.status == "passed"
    assert len(res.stdout.encode("utf-8")) <= MAX_OUTPUT_BYTES + 200
    assert "[Output truncated: maximum limit exceeded]" in res.stdout


def test_output_truncation_large_stderr(runner):
    """Programs emitting massive stderr must have output truncated to 64KB."""
    req = ExecutionRequest(
        language="python",
        source_code="import sys\nsys.stderr.write('E' * 100000)\nsys.exit(1)",
    )
    res = runner.run(req)
    assert res.status == "runtime_error"
    assert len(res.stderr.encode("utf-8")) <= MAX_OUTPUT_BYTES + 200
    assert "[Output truncated: maximum limit exceeded]" in res.stderr


def test_docker_worker_unavailability():
    docker_runner = DockerCodeRunner()
    with patch.object(DockerCodeRunner, "is_available", return_value=False):
        with pytest.raises(WorkerUnavailableError) as exc_info:
            docker_runner.run(ExecutionRequest(language="python", source_code="print(1)"))
        assert "not running or unreachable" in str(exc_info.value).lower()


def test_docker_security_invocation_flags():
    """Verify that Docker invocation enforces all mandated security flags."""
    docker_runner = DockerCodeRunner()
    mock_capture = MagicMock()
    mock_capture.return_value = (0, json.dumps({"status": "passed", "stdout": "ok", "stderr": ""}).encode("utf-8"), b"", False)

    with patch.object(DockerCodeRunner, "is_available", return_value=True):
        with patch("runner._run_with_bounded_capture", mock_capture):
            with patch.object(DockerCodeRunner, "_force_cleanup_container") as mock_cleanup:
                req = ExecutionRequest(language="python", source_code="print('ok')")
                res = docker_runner.run(req)
                assert res.status == "passed"

                # Check the arguments passed to _run_with_bounded_capture
                docker_args = mock_capture.call_args[0][0]
                assert docker_args[0] == "docker"
                assert docker_args[1] == "run"
                assert "--rm" in docker_args
                assert "-i" in docker_args
                assert "--name" in docker_args
                assert "--network" in docker_args and docker_args[docker_args.index("--network") + 1] == "none"
                assert "--memory" in docker_args and docker_args[docker_args.index("--memory") + 1] == "512m"
                assert "--memory-swap" in docker_args and docker_args[docker_args.index("--memory-swap") + 1] == "512m"
                assert "--cpus" in docker_args and docker_args[docker_args.index("--cpus") + 1] == "1.0"
                assert "--pids-limit" in docker_args and docker_args[docker_args.index("--pids-limit") + 1] == "64"
                assert "--read-only" in docker_args
                assert "--tmpfs" in docker_args and docker_args[docker_args.index("--tmpfs") + 1] == "/tmp:rw,noexec,nosuid,size=64m"
                assert "--user" in docker_args and docker_args[docker_args.index("--user") + 1] == "1001:1001"
                assert "--cap-drop" in docker_args and docker_args[docker_args.index("--cap-drop") + 1] == "ALL"
                assert "--security-opt" in docker_args and docker_args[docker_args.index("--security-opt") + 1] == "no-new-privileges:true"

                # Ensure cleanup was called
                mock_cleanup.assert_called()


def test_docker_runner_force_cleanup_on_timeout():
    """Verify that container is forcibly cleaned up when execution times out."""
    docker_runner = DockerCodeRunner()

    with patch.object(DockerCodeRunner, "is_available", return_value=True):
        with patch("runner._run_with_bounded_capture", return_value=(-1, b"", b"", True)):
            with patch.object(DockerCodeRunner, "_force_cleanup_container") as mock_cleanup:
                req = ExecutionRequest(language="python", source_code="while True: pass")
                res = docker_runner.run(req)
                assert res.status == "timeout"
                assert mock_cleanup.called
                assert mock_cleanup.call_args[0][0].startswith("debugarena-runner-")


def test_docker_execution_real_when_available():
    """
    Executes against real Docker if daemon is available on the machine.
    If Docker is not running in this environment, skips with an explanatory message.
    """
    if not DockerCodeRunner.is_available():
        pytest.skip("Docker daemon is not running on this host; skipping live container test.")

    docker_runner = DockerCodeRunner()
    req = ExecutionRequest(language="python", source_code="print('Hello from isolated Docker!')")
    res = docker_runner.run(req)
    assert res.status == "passed"
    assert "Hello from isolated Docker!" in res.stdout
