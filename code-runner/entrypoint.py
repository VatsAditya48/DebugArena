#!/usr/bin/env python3
"""
DebugArena Code Runner - Container Entrypoint Harness
Reads an execution request from standard input, compiles/runs the code
in an isolated child process, enforces timeouts, captures metrics, and writes
a JSON result to standard output.
"""

from __future__ import annotations

import json
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import threading
import time


# Enforce hard resource limits
MAX_OUTPUT_BYTES = 65536  # 64 KB maximum stdout / stderr
MAX_SOURCE_CODE_BYTES = 65536  # 64 KB source code limit
MAX_STDIN_BYTES = 32768  # 32 KB input limit


def _truncate_output(text: str, max_bytes: int = MAX_OUTPUT_BYTES) -> str:
    """Truncates output to max_bytes to prevent memory exhaustion / log bombing."""
    if not text:
        return text
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) > max_bytes:
        truncated = encoded[:max_bytes].decode("utf-8", errors="ignore")
        return truncated + "\n[Output truncated: maximum limit exceeded]"
    return text


def _sanitize_output(text: str, tmp_dir: str) -> str:
    """Removes temporary filesystem paths from tracebacks and error messages."""
    if not text:
        return text
    sanitized = text.replace(tmp_dir + os.sep, "").replace(tmp_dir + "/", "").replace(tmp_dir, "")
    return _truncate_output(sanitized)


def _run_with_bounded_capture(
    cmd: list[str],
    input_text: str,
    timeout_seconds: float,
    cwd: str,
    env: dict,
) -> tuple[int, str, str, bool]:
    """
    Executes cmd in child process with bounded memory capture.
    Limits buffered stdout/stderr to MAX_OUTPUT_BYTES during execution.
    """
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=cwd,
        env=env,
    )

    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []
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
                if length_ref[0] < MAX_OUTPUT_BYTES:
                    to_keep = chunk[: MAX_OUTPUT_BYTES - length_ref[0]]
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

    try:
        if input_text and proc.stdin:
            proc.stdin.write(input_text)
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

    stdout_str = "".join(stdout_chunks)
    stderr_str = "".join(stderr_chunks)
    if stdout_exceeded[0]:
        stdout_str += "\n[Output truncated: maximum limit exceeded]"
    if stderr_exceeded[0]:
        stderr_str += "\n[Output truncated: maximum limit exceeded]"
    exit_code = proc.returncode if proc.returncode is not None else -1

    return exit_code, stdout_str, stderr_str, timed_out


def _detect_python_syntax_error(file_path: str) -> str | None:
    try:
        py_compile.compile(file_path, doraise=True)
        return None
    except py_compile.PyCompileError as exc:
        return str(exc.msg) if hasattr(exc, "msg") else str(exc)
    except Exception as exc:
        return str(exc)


def _detect_node_syntax_error(file_path: str) -> str | None:
    try:
        res = subprocess.run(
            ["node", "--check", file_path],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if res.returncode != 0:
            return res.stderr.strip() or "Syntax error in JavaScript source"
        return None
    except Exception as exc:
        return str(exc)


def run_code(payload: dict) -> dict:
    language = str(payload.get("language", "")).lower().strip()
    source_code = str(payload.get("source_code", ""))
    test_input = str(payload.get("stdin", ""))
    timeout_seconds = float(payload.get("timeout_seconds", 5.0))
    entry_function = payload.get("entry_function")

    # Enforce hard limits
    timeout_seconds = min(max(0.5, timeout_seconds), 5.0)

    # Normalize language name
    if language in ("python", "python3", "py"):
        lang_type = "python"
    elif language in ("javascript", "js", "node", "nodejs"):
        lang_type = "javascript"
    else:
        return {
            "status": "error",
            "stdout": "",
            "stderr": f"Unsupported language: '{language}'",
            "exit_code": None,
            "execution_time_ms": 0,
            "error_message": f"Language '{language}' is not supported. Supported: python, javascript",
        }

    # Validate source code and input byte limits
    if len(source_code.encode("utf-8", errors="replace")) > MAX_SOURCE_CODE_BYTES:
        return {
            "status": "error",
            "stdout": "",
            "stderr": "Source code size exceeds maximum limit of 64KB.",
            "exit_code": 1,
            "execution_time_ms": 0,
            "error_message": "Source code size exceeds maximum limit of 64KB.",
        }

    if len(test_input.encode("utf-8", errors="replace")) > MAX_STDIN_BYTES:
        return {
            "status": "error",
            "stdout": "",
            "stderr": "Input size exceeds maximum limit of 32KB.",
            "exit_code": 1,
            "execution_time_ms": 0,
            "error_message": "Input size exceeds maximum limit of 32KB.",
        }

    # Create temporary scratch execution directory in /tmp
    tmp_dir = tempfile.mkdtemp(prefix="arena_exec_")

    try:
        if lang_type == "python":
            source_file = os.path.join(tmp_dir, "solution.py")
            with open(source_file, "w", encoding="utf-8") as f:
                f.write(source_code)

            # Check syntax first
            syntax_err = _detect_python_syntax_error(source_file)
            if syntax_err:
                clean_err = _sanitize_output(syntax_err, tmp_dir)
                return {
                    "status": "syntax_error",
                    "stdout": "",
                    "stderr": clean_err,
                    "exit_code": 1,
                    "execution_time_ms": 0,
                    "error_message": clean_err,
                }

            # Prepare script to execute
            if entry_function:
                # Wrap with a caller invoking the target function
                runner_file = os.path.join(tmp_dir, "run_wrapper.py")
                wrapper_code = f"""import ast
import json
import sys
import solution

def _parse_args(raw_input):
    raw_input = raw_input.strip()
    if not raw_input:
        return ()
    try:
        parsed = ast.literal_eval(f"({{raw_input}},)")
        return parsed
    except Exception:
        try:
            parsed = json.loads(f"[{{raw_input}}]")
            return tuple(parsed)
        except Exception:
            return (raw_input,)

raw = sys.stdin.read()
args = _parse_args(raw)
target_func = getattr(solution, {json.dumps(entry_function)})
res = target_func(*args)
if res is not None:
    if isinstance(res, (list, dict, tuple, bool, int, float)):
        print(json.dumps(res))
    else:
        print(res)
"""
                with open(runner_file, "w", encoding="utf-8") as f:
                    f.write(wrapper_code)
                cmd = [sys.executable, "-u", runner_file]
            else:
                cmd = [sys.executable, "-u", source_file]

        elif lang_type == "javascript":
            source_file = os.path.join(tmp_dir, "solution.js")
            with open(source_file, "w", encoding="utf-8") as f:
                f.write(source_code)

            syntax_err = _detect_node_syntax_error(source_file)
            if syntax_err:
                clean_err = _sanitize_output(syntax_err, tmp_dir)
                return {
                    "status": "syntax_error",
                    "stdout": "",
                    "stderr": clean_err,
                    "exit_code": 1,
                    "execution_time_ms": 0,
                    "error_message": clean_err,
                }

            if entry_function:
                runner_file = os.path.join(tmp_dir, "run_wrapper.js")
                wrapper_code = f"""const fs = require('fs');
const solution = require('./solution.js');

function parseArgs(raw) {{
    raw = raw.trim();
    if (!raw) return [];
    try {{
        return JSON.parse(`[${{raw}}]`);
    }} catch (e) {{
        return [raw];
    }}
}}

const raw = fs.readFileSync(0, 'utf-8');
const args = parseArgs(raw);
const fn = solution[{json.dumps(entry_function)}] || (typeof solution === 'function' ? solution : null);
if (!fn) {{
    console.error(`Entry function '{entry_function}' not exported in solution.`);
    process.exit(1);
}}
const result = fn(...args);
if (result !== undefined) {{
    console.log(typeof result === 'object' ? JSON.stringify(result) : result);
}}
"""
                with open(runner_file, "w", encoding="utf-8") as f:
                    f.write(wrapper_code)
                cmd = ["node", runner_file]
            else:
                cmd = ["node", source_file]

        # Execute in child process with wall-clock timing and bounded capture
        start_time = time.perf_counter()
        try:
            exit_code, raw_stdout, raw_stderr, timed_out = _run_with_bounded_capture(
                cmd,
                input_text=test_input,
                timeout_seconds=timeout_seconds,
                cwd=tmp_dir,
                env={"PYTHONPATH": tmp_dir, "NODE_PATH": tmp_dir, "PATH": os.environ.get("PATH", "")},
            )
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)

            if timed_out:
                return {
                    "status": "timeout",
                    "stdout": "",
                    "stderr": f"Execution timed out after {timeout_seconds} seconds.",
                    "exit_code": -1,
                    "execution_time_ms": elapsed_ms,
                    "error_message": f"Execution timed out after {timeout_seconds} seconds.",
                }

            stdout = _sanitize_output(raw_stdout, tmp_dir)
            stderr = _sanitize_output(raw_stderr, tmp_dir)

            if exit_code == 0:
                return {
                    "status": "passed",
                    "stdout": stdout,
                    "stderr": stderr,
                    "exit_code": 0,
                    "execution_time_ms": elapsed_ms,
                    "error_message": None,
                }
            elif exit_code == 137 or "MemoryError" in stderr:
                return {
                    "status": "memory_limit_exceeded",
                    "stdout": stdout,
                    "stderr": stderr,
                    "exit_code": exit_code,
                    "execution_time_ms": elapsed_ms,
                    "error_message": "Process terminated: memory limit exceeded (512MB max).",
                }
            else:
                clean_err_msg = _sanitize_output(stderr.strip() or f"Process exited with error code {exit_code}", tmp_dir)
                return {
                    "status": "runtime_error",
                    "stdout": stdout,
                    "stderr": stderr,
                    "exit_code": exit_code,
                    "execution_time_ms": elapsed_ms,
                    "error_message": clean_err_msg,
                }

        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            clean_err = _sanitize_output(str(exc), tmp_dir)
            return {
                "status": "error",
                "stdout": "",
                "stderr": clean_err,
                "exit_code": 1,
                "execution_time_ms": elapsed_ms,
                "error_message": clean_err,
            }

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main():
    try:
        raw_input = sys.stdin.read()
        if not raw_input.strip():
            result = {
                "status": "error",
                "stdout": "",
                "stderr": "Empty input payload provided to runner.",
                "exit_code": 1,
                "execution_time_ms": 0,
                "error_message": "Empty input payload.",
            }
        else:
            payload = json.loads(raw_input)
            result = run_code(payload)
    except Exception as exc:
        result = {
            "status": "error",
            "stdout": "",
            "stderr": str(exc),
            "exit_code": 1,
            "execution_time_ms": 0,
            "error_message": f"Runner internal error: {exc}",
        }

    sys.stdout.write(json.dumps(result))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
