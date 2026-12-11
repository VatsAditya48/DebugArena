# DebugArena — Secure Code Execution Engine (`code-runner/`)

## 1. Overview & Architecture

The **DebugArena Code Runner** is a secure, sandboxed execution service designed to compile and execute untrusted candidate submissions in real time. It isolates user-submitted code from the core FastAPI application and host filesystem.

```
                      FastAPI Backend
                    (/candidate/.../run)
                             │
                             ▼
                 [CodeExecutionService]
                             │
                             ▼
                     [DockerCodeRunner]
                             │
                             ▼
               [Ephemeral Docker Container]
                • alpine:3.20 (Non-root user 1001:1001)
                • Read-only root FS (--read-only)
                • No network (--network none)
                • 512MB RAM cap (--memory 512m --memory-swap 512m)
                • 1.0 CPU quota (--cpus 1.0)
                • Fork-bomb guard (--pids-limit 64)
                • Dropped caps (--cap-drop ALL)
                • No new privileges (--security-opt no-new-privileges:true)
                • Forced cleanup on timeout/failure (--name + docker rm -f)
                • 64KB stdout/stderr truncation
```

> **Security Mandate:** Untrusted candidate-submitted code **never** runs directly on the FastAPI host. Docker is mandatory for real candidate execution. If the Docker daemon is unreachable, the API returns a controlled HTTP 503 error. Subprocess execution is strictly restricted to trusted test fixtures in explicitly isolated unit tests.

---

## 2. Supported Languages

| Language | Runtime | Pre-Execution Syntax Check | Execution Binary |
|---|---|---|---|
| **Python 3** | Python 3.12+ | `py_compile.compile()` | `python3 -u` |
| **JavaScript** | Node.js v20+ / v22+ | `node --check` | `node` |

---

## 3. Docker Security Configuration & Hardening

When running candidate code, containers are created with strict defense-in-depth security flags:

```bash
docker run --rm -i \
  --name debugarena-runner-<uuid> \
  --network none \
  --memory 512m \
  --memory-swap 512m \
  --cpus 1.0 \
  --pids-limit 64 \
  --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --user 1001:1001 \
  --cap-drop ALL \
  --security-opt no-new-privileges:true \
  debugarena-runner:latest
```

### Security Guardrails
1. **Zero In-Process Execution:** Untrusted candidate code is **never** executed inside the FastAPI process. Python `eval()` and `exec()` are strictly forbidden.
2. **Mandatory Containerization & No Fallback:** Docker execution is mandatory. The unsafe `auto` fallback has been completely removed to prevent accidental host execution.
3. **Container Name Tracking & Guaranteed Cleanup:** Every container is spawned with a unique tracked name (`debugarena-runner-<uuid>`). On timeout, worker error, cancellation, or success, an explicit `docker rm -f` is executed in a `finally` block to prevent orphaned containers on the Docker daemon.
4. **Network Egress Isolation (`--network none`):** The container is launched in an isolated network namespace with only a disconnected loopback interface, preventing data exfiltration, reverse shells, and external network requests.
5. **Memory Limits (`--memory 512m` & `--memory-swap 512m`):** Hard cgroup memory ceiling. Attempting to allocate more than 512MB triggers the kernel OOM-killer (exit code 137). Swap is matched to memory to prevent swap-exhaustion attacks.
6. **CPU Restrictions (`--cpus 1.0`):** Limits CPU core utilization to 1.0 core, preventing CPU starvation of the host.
7. **Process Limit / Fork-Bomb Protection (`--pids-limit 64`):** Restricts the maximum number of simultaneous processes and threads, neutralizing fork bombs.
8. **Read-Only Root Filesystem (`--read-only`):** Disables writes to all container root binaries and libraries.
9. **Ephemeral Scratch Space (`--tmpfs /tmp:rw,noexec,nosuid,size=64m`):** Temporary files are stored in volatile RAM tmpfs and mounted with `noexec` and `nosuid` flags, preventing dropped binaries from being executed.
10. **Dropped Linux Capabilities (`--cap-drop ALL`):** Strips all root capabilities (`CAP_NET_ADMIN`, `CAP_SYS_ADMIN`, `CAP_CHROOT`, etc.).
11. **Privilege Escalation Prevention (`--security-opt no-new-privileges:true`):** Prevents processes inside the container from gaining additional privileges via `setuid`/`setgid` binaries.
12. **Unprivileged User (`--user 1001:1001`):** Executes exclusively under the unprivileged `sandbox` user.
13. **Bounded Streaming Output Capture (Host Memory Guard):** Standard `subprocess.run(..., capture_output=True)` buffers unbounded bytes in host RAM before decoding, exposing the host to OOM if a container dumps millions of bytes. DebugArena uses `_run_with_bounded_capture()` on both host runner and container entrypoint: dedicated background reader threads read fixed 8KB chunks and strictly clamp total buffered bytes (`MAX_CAPTURE_BYTES = 262144` on host, `MAX_OUTPUT_BYTES = 65536` on container child process), discarding subsequent chunks in real time and appending `[Output truncated: maximum limit exceeded]`. This guarantees host memory cannot be exhausted by runaway stdout/stderr.
14. **Path Sanitization:** Container scratch paths (`/tmp/arena_exec_...`) are stripped from syntax errors and exception messages to prevent infrastructure information disclosure.
15. **Payload Size Limits:** Source code is capped at 64KB (`max_source_code_bytes = 65536`) and stdin input at 32KB (`max_stdin_bytes = 32768`).
16. **Hidden Test-Case Secrecy:** The candidate test run API **never** passes hidden test cases to the client or the runner.

---

## 4. Known Security Limitations & Recommendations

1. **Shared Kernel Architecture:** Standard Docker containers share the host Linux kernel. A kernel zero-day vulnerability (privilege escalation) could theoretically allow container breakout if seccomp filters are bypassed.
   - *Cloud Hardening Recommendation:* In high-assurance multi-tenant production deployments, pair Docker with **gVisor (`runsc`)** or **Kata Containers (microVMs)** for virtualized kernel boundaries.
2. **Windows Desktop Differences:** On Windows developer workstations, Docker runs inside a lightweight WSL2 VM. Cgroup limits are enforced inside the WSL2 Linux subsystem. When the Docker daemon is stopped, candidate execution safely returns HTTP 503.

---

## 5. Local Setup & Testing Instructions

### A. Building the Docker Sandbox Image
From the project root directory:

```powershell
docker build -t debugarena-runner:latest code-runner/
```

### B. Manually Testing the Image
Send a test payload to the container over stdin:

```powershell
# Windows PowerShell
$payload = '{"language":"python","source_code":"print(40 + 2)","stdin":""}'
$payload | docker run --rm -i --network none debugarena-runner:latest

# Output:
# {"status": "passed", "stdout": "42\n", "stderr": "", "exit_code": 0, "execution_time_ms": 32, "error_message": null}
```

### C. Backend Configuration Options
In `backend/.env`:

```env
# Execution engine backend: "docker" strictly required in production
CODE_RUNNER_BACKEND=docker
CODE_RUNNER_IMAGE=debugarena-runner:latest
CODE_RUNNER_TIMEOUT_SECONDS=5.0
```

---

## 6. API Request & Response Contracts

### Endpoint
`POST /api/v1/candidate/assessments/{assessment_id}/challenges/{challenge_id}/run`

**Headers:**
```http
Authorization: Bearer <candidate_token>
Content-Type: application/json
```

**Request Body (Public Test Cases Run):**
```json
{
  "language": "python",
  "source_code": "import sys\nlines = sys.stdin.read().split()\nprint(int(lines[0]) + int(lines[1]))"
}
```

**Request Body (Custom Input Run):**
```json
{
  "language": "javascript",
  "source_code": "const fs = require('fs'); const lines = fs.readFileSync(0, 'utf-8').split(/\\s+/); console.log(Number(lines[0]) + Number(lines[1]));",
  "custom_input": "15 25"
}
```

**Response (200 OK):**
```json
{
  "challenge_id": "8f3e2b1a-...",
  "language": "python",
  "status": "passed",
  "total_cases": 2,
  "passed_cases": 2,
  "results": [
    {
      "test_case_id": "3c4d5e6f-...",
      "input": "5\n10",
      "expected_output": "15",
      "actual_output": "15\n",
      "passed": true,
      "status": "passed",
      "execution_time_ms": 48,
      "stderr": null,
      "error_message": null
    },
    {
      "test_case_id": "7a8b9c0d-...",
      "input": "100\n200",
      "expected_output": "300",
      "actual_output": "300\n",
      "passed": true,
      "status": "passed",
      "execution_time_ms": 42,
      "stderr": null,
      "error_message": null
    }
  ],
  "overall_execution_time_ms": 90
}
```

**Error Responses:**
- `401 Unauthorized`: Missing or invalid Bearer token.
- `403 Forbidden`: Candidate role required, or assessment attempt is expired/completed.
- `404 Not Found`: Assessment attempt or challenge not found.
- `422 Unprocessable Content`: Unsupported language, blank code, or code exceeds 64KB.
- `503 Service Unavailable`: Execution worker daemon unreachable (no fallback to host).
