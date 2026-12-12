# SPDX-License-Identifier: Apache-2.0
"""Retriva workspace runner (Spec 053 §7, Phase 3).

A small HTTP service in its own container (``retriva-workspace``).  It
receives one Python program with its input files, runs it inside a
fresh nsjail sandbox and returns the declared output files.  It uses
the standard library only: the data libraries in the image are for the
jailed code, never imported here.

Isolation (I-5), per run:
- new user, PID, mount, IPC, UTS and network namespaces; the network
  namespace is empty (the loopback interface stays down);
- only /usr, /lib, /lib64, the dynamic-linker cache, the program
  (/code, read-only), the inputs (/in, read-only), the outputs (/out,
  writable) and a size-limited tmpfs at /tmp are mounted; nothing else
  of the container (not this runner, not other runs) is visible;
- an unprivileged user (65534), no environment beyond a fixed list, a
  seccomp policy (policy.kafel), wall-time, CPU, address-space,
  process, open-file and file-size limits;
- runs are serialized and every run directory is deleted afterwards,
  so two runs share no file or process.

API (internal network, Core only):
- ``GET /health`` → ``{"status": "ok", "runtime_digest": ...}``;
- ``POST /run`` with ``{"code", "inputs": [{"name", "content_b64"}],
  "outputs": [names], "limits": {...}}`` → ``{"status", "limit",
  "exit_code", "stdout", "stderr", "outputs": [{"name", "content_b64",
  "size"}], "duration_ms", "runtime_digest"}``.

Status is SUCCEEDED, FAILED or TIMED_OUT; ``limit`` names the limit
that stopped the run (wall_time, cpu_time, memory, processes, output),
and then no output is returned.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

NSJAIL = os.environ.get("WORKSPACE_NSJAIL", "/usr/local/bin/nsjail")
PYTHON = os.environ.get("WORKSPACE_PYTHON", "/usr/local/bin/python3")
POLICY = os.environ.get("WORKSPACE_SECCOMP_POLICY",
                        "/opt/workspace/policy.kafel")
WORK_ROOT = Path(os.environ.get("WORKSPACE_WORK_DIR", "/work"))
DIGEST_FILE = Path(os.environ.get("WORKSPACE_DIGEST_FILE",
                                  "/opt/workspace/RUNTIME_DIGEST"))

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
STREAM_CAP = 16 * 1024
MAX_BODY = 160 * 1024 * 1024
MAX_CODE = 400 * 1024   # bytes: 100000 characters of UTF-8
MAX_OUTPUTS = 5
JAIL_UID = 65534

DEFAULT_LIMITS = {
    "wall_time_s": 60, "cpu_time_s": 60, "memory_mib": 1024,
    "processes": 32, "output_mib": 50, "input_mib": 100, "tmp_mib": 128,
}
#: Upper bounds the caller cannot exceed.
MAX_LIMITS = {
    "wall_time_s": 300, "cpu_time_s": 300, "memory_mib": 4096,
    "processes": 128, "output_mib": 200, "input_mib": 200, "tmp_mib": 512,
}

#: The only environment the jailed program sees (A-22).
JAIL_ENV = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "HOME": "/tmp",
    "LANG": "C.UTF-8",
    "MPLBACKEND": "Agg",
    "MPLCONFIGDIR": "/tmp",
    "OPENBLAS_NUM_THREADS": "1",
    "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
}

_run_lock = threading.Lock()


class RunError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message
        super().__init__(message)


def runtime_digest() -> str:
    try:
        return DIGEST_FILE.read_text(encoding="ascii").strip()
    except OSError:
        return "unknown"


def _limits(requested: Optional[Dict[str, Any]]) -> Dict[str, int]:
    out = dict(DEFAULT_LIMITS)
    for key, value in (requested or {}).items():
        if key not in DEFAULT_LIMITS:
            raise RunError(400, "INVALID_REQUEST", f"unknown limit {key}")
        if isinstance(value, bool) or not isinstance(value, int) \
                or not 1 <= value <= MAX_LIMITS[key]:
            raise RunError(400, "INVALID_REQUEST",
                           f"limit {key} must be 1-{MAX_LIMITS[key]}")
        out[key] = value
    return out


def _validate(body: Dict[str, Any]) -> Tuple[str, List[Tuple[str, bytes]],
                                              List[str], Dict[str, int]]:
    if not isinstance(body, dict):
        raise RunError(400, "INVALID_REQUEST", "body must be an object")
    unknown = set(body) - {"code", "inputs", "outputs", "limits"}
    if unknown:
        raise RunError(400, "INVALID_REQUEST", "unknown fields")
    code = body.get("code")
    if not isinstance(code, str) or not code.strip() \
            or len(code.encode("utf-8")) > MAX_CODE:
        raise RunError(400, "INVALID_REQUEST",
                       f"code must be 1-{MAX_CODE} bytes")
    limits = _limits(body.get("limits"))
    inputs: List[Tuple[str, bytes]] = []
    total = 0
    for item in body.get("inputs") or []:
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise RunError(400, "INVALID_REQUEST", "invalid input name")
        if any(name == n for n, _ in inputs):
            raise RunError(400, "INVALID_REQUEST", "duplicate input name")
        try:
            data = base64.b64decode(item.get("content_b64", ""),
                                    validate=True)
        except (ValueError, TypeError):
            raise RunError(400, "INVALID_REQUEST", "invalid input content")
        total += len(data)
        inputs.append((name, data))
    if total > limits["input_mib"] * 1024 * 1024:
        raise RunError(413, "INPUT_TOO_LARGE", "inputs exceed the limit")
    outputs = body.get("outputs") or []
    if (not isinstance(outputs, list) or len(outputs) > MAX_OUTPUTS
            or not all(isinstance(n, str) and NAME_RE.match(n)
                       for n in outputs)
            or len(set(outputs)) != len(outputs)):
        raise RunError(400, "INVALID_REQUEST",
                       f"outputs must be up to {MAX_OUTPUTS} distinct names")
    return code, inputs, outputs, limits


def nsjail_command(run_dir: Path, limits: Dict[str, int]) -> List[str]:
    """The nsjail invocation for one run (pure; unit-tested)."""
    cmd = [
        NSJAIL, "--mode", "o", "--quiet",
        "--log", str(run_dir / "nsjail.log"),
        "--hostname", "workspace",
        "--iface_no_lo",
        "--disable_proc",
        "--user", str(JAIL_UID), "--group", str(JAIL_UID),
        "--cwd", "/tmp",
        "--time_limit", str(limits["wall_time_s"]),
        "--rlimit_cpu", str(limits["cpu_time_s"]),
        "--rlimit_as", str(limits["memory_mib"]),
        # RLIMIT_NPROC counts the runner's own processes too.
        "--rlimit_nproc", str(limits["processes"] + 4),
        "--rlimit_fsize", str(limits["output_mib"]),
        "--rlimit_nofile", "128",
        "--rlimit_core", "0",
        "--seccomp_policy", POLICY,
        "-R", "/usr", "-R", "/lib",
        "-R", "/etc/ld.so.cache",
        "-s", "/usr/bin:/bin",
        "-R", f"{run_dir / 'code'}:/code",
        "-R", f"{run_dir / 'in'}:/in",
        "-B", f"{run_dir / 'out'}:/out",
        "-m", f"none:/tmp:tmpfs:size={limits['tmp_mib'] * 1024 * 1024}",
    ]
    if Path("/lib64").exists():
        cmd += ["-R", "/lib64"]
    for key, value in JAIL_ENV.items():
        cmd += ["-E", f"{key}={value}"]
    cmd += ["--", PYTHON, "-I", "-B", "/code/main.py"]
    return cmd


def _head(path: Path) -> str:
    try:
        with open(path, "rb") as fh:
            data = fh.read(STREAM_CAP + 1)
    except OSError:
        return ""
    text = data[:STREAM_CAP].decode("utf-8", errors="replace")
    return text + ("\n[truncated]" if len(data) > STREAM_CAP else "")


def classify(returncode: Optional[int], elapsed: float,
             limits: Dict[str, int], stderr: str, nsjail_log: str,
             wall_killed: bool) -> Tuple[str, Optional[str]]:
    """(status, limit) from the run's outcome (pure; unit-tested)."""
    if wall_killed or "run time >= time limit" in nsjail_log \
            or (returncode == 137
                and elapsed >= limits["wall_time_s"] - 0.5):
        return "TIMED_OUT", "wall_time"
    if returncode == 128 + 24:          # SIGXCPU
        return "TIMED_OUT", "cpu_time"
    if returncode == 137:
        # nsjail sets the CPU rlimit soft = hard, so the kernel sends
        # SIGKILL (not SIGXCPU) at the limit; a kill before the wall
        # time is the CPU limit.
        return "TIMED_OUT", "cpu_time"
    if returncode == 128 + 25:          # SIGXFSZ
        return "FAILED", "output"
    if returncode == 0:
        return "SUCCEEDED", None
    tail = stderr[-4000:]
    if "MemoryError" in tail or "Unable to allocate" in tail \
            or "Cannot allocate memory" in tail:
        return "FAILED", "memory"
    if "Resource temporarily unavailable" in tail and (
            "fork" in tail or "spawn" in tail or "thread" in tail.lower()
            or "BlockingIOError" in tail):
        return "FAILED", "processes"
    if "No space left on device" in tail or "File too large" in tail:
        return "FAILED", "output"
    return "FAILED", None


def collect_outputs(out_dir: Path, declared: List[str],
                    cap_bytes: int) -> Tuple[List[Dict[str, Any]],
                                             Optional[str]]:
    """Declared regular files only; undeclared files are ignored
    (A-26).  Returns (outputs, limit) — limit "output" when the total
    exceeds the cap, and then no output."""
    found: List[Dict[str, Any]] = []
    total = 0
    for name in declared:
        path = out_dir / name
        try:
            st = os.lstat(path)
        except OSError:
            continue
        import stat as _stat
        if not _stat.S_ISREG(st.st_mode):
            continue
        total += st.st_size
        if total > cap_bytes:
            return [], "output"
        found.append({"name": name, "path": path, "size": st.st_size})
    out = []
    for item in found:
        data = item["path"].read_bytes()
        out.append({"name": item["name"], "size": len(data),
                    "content_b64": base64.b64encode(data).decode("ascii")})
    return out, None


def run(body: Dict[str, Any]) -> Dict[str, Any]:
    code, inputs, outputs, limits = _validate(body)
    with _run_lock:
        run_dir = WORK_ROOT / uuid.uuid4().hex
        try:
            for sub in ("code", "in", "out"):
                (run_dir / sub).mkdir(parents=True)
            (run_dir / "code" / "main.py").write_text(code, encoding="utf-8")
            for name, data in inputs:
                (run_dir / "in" / name).write_bytes(data)
                os.chmod(run_dir / "in" / name, 0o444)
            stdout_path = run_dir / "stdout"
            stderr_path = run_dir / "stderr"
            started = time.monotonic()
            wall_killed = False
            with open(stdout_path, "wb") as out, \
                    open(stderr_path, "wb") as err:
                proc = subprocess.Popen(
                    nsjail_command(run_dir, limits), stdin=subprocess.DEVNULL,
                    stdout=out, stderr=err, env={}, close_fds=True)
                try:
                    proc.wait(timeout=limits["wall_time_s"] + 10)
                except subprocess.TimeoutExpired:
                    wall_killed = True
                    proc.kill()
                    proc.wait()
            elapsed = time.monotonic() - started
            stdout = _head(stdout_path)
            stderr = _head(stderr_path)
            log = _head(run_dir / "nsjail.log")
            status, limit = classify(proc.returncode, elapsed, limits,
                                     stderr, log, wall_killed)
            files: List[Dict[str, Any]] = []
            if status == "SUCCEEDED":
                files, limit = collect_outputs(
                    run_dir / "out", outputs,
                    limits["output_mib"] * 1024 * 1024)
                if limit:
                    status = "FAILED"
            return {"status": status, "limit": limit,
                    "exit_code": proc.returncode,
                    "stdout": stdout, "stderr": stderr,
                    "outputs": files,
                    "duration_ms": int(elapsed * 1000),
                    "runtime_digest": runtime_digest()}
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "retriva-workspace"

    def log_message(self, fmt, *args):  # content-free access log
        sys.stderr.write(f"{self.command} {self.path.split('?')[0]} "
                         f"{args[1] if len(args) > 1 else ''}\n")

    def _send(self, status: int, body: Dict[str, Any]) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            self._send(200, {"status": "ok",
                             "runtime_digest": runtime_digest()})
        else:
            self._send(404, {"error_code": "NOT_FOUND"})

    def do_POST(self):
        if self.path != "/run":
            self._send(404, {"error_code": "NOT_FOUND"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                raise RunError(413, "INPUT_TOO_LARGE", "body too large")
            body = json.loads(self.rfile.read(length))
            self._send(200, run(body))
        except RunError as exc:
            self._send(exc.status, {"error_code": exc.code,
                                    "message": exc.message})
        except json.JSONDecodeError:
            self._send(400, {"error_code": "INVALID_REQUEST",
                             "message": "body is not JSON"})
        except Exception as exc:  # noqa: BLE001
            sys.stderr.write(f"run failed: {type(exc).__name__}\n")
            self._send(500, {"error_code": "RUNNER_ERROR",
                             "message": "the run could not be executed"})


def main() -> None:
    port = int(os.environ.get("WORKSPACE_PORT", "8090"))
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
