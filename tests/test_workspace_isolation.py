# SPDX-License-Identifier: Apache-2.0
"""Spec 053 §7.3 isolation and limits against the REAL workspace image
(acceptance A-21 to A-24, A-29).  No mocks: each test sends a program
to a running ``retriva-workspace`` container started with the
documented options.

Skipped unless the Docker CLI works and the image exists
(``RETRIVA_WORKSPACE_TEST_IMAGE``, default ``retriva-workspace:dev``;
build it with ``docker build -t retriva-workspace:dev workspace_runner``).
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid

import pytest

IMAGE = os.environ.get("RETRIVA_WORKSPACE_TEST_IMAGE",
                       "retriva-workspace:dev")
PROBE_IMAGE = os.environ.get("RETRIVA_WORKSPACE_PROBE_IMAGE",
                             "python:3.12-slim")
from pathlib import Path

#: The deployment's seccomp profile (Docker's default plus nsjail's
#: namespace calls); the tests run the container exactly as deployed.
SECCOMP = Path(__file__).resolve().parents[1] / "workspace_runner" / \
    "seccomp.json"
RUN_OPTS = ["--user", "10001:10001", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--security-opt", f"seccomp={SECCOMP}", "--read-only",
            "--tmpfs", "/work:size=400m,uid=10001,gid=10001"]


def _docker(*args, check=True, timeout=120):
    return subprocess.run(["docker", *args], capture_output=True, text=True,
                          check=check, timeout=timeout)


def _available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return _docker("image", "inspect", IMAGE, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


pytestmark = pytest.mark.skipif(
    not _available(), reason=f"docker or the image {IMAGE} is unavailable")


def _wait_health(url: str) -> None:
    for _ in range(50):
        try:
            with urllib.request.urlopen(url + "/health", timeout=2) as r:
                if json.load(r)["status"] == "ok":
                    return
        except (OSError, ValueError):
            time.sleep(0.2)
    raise RuntimeError("runner did not become healthy")


@pytest.fixture(scope="module")
def runner_url():
    name = f"ws-test-{uuid.uuid4().hex[:8]}"
    _docker("run", "-d", "--name", name, *RUN_OPTS,
            "-p", "127.0.0.1::8090", IMAGE)
    try:
        port = _docker("port", name, "8090").stdout.strip().split(":")[-1]
        url = f"http://127.0.0.1:{port}"
        _wait_health(url)
        yield url
    finally:
        _docker("rm", "-f", name, check=False)


def run(url, code, *, limits=None, inputs=(), outputs=()):
    body = {"code": code, "outputs": list(outputs),
            "inputs": [{"name": n, "content_b64":
                        base64.b64encode(d).decode()} for n, d in inputs]}
    if limits:
        body["limits"] = limits
    req = urllib.request.Request(url + "/run", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=400) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        return json.load(exc)


# --- A-21: no network ---------------------------------------------------------

def test_a21_no_network(runner_url):
    out = run(runner_url, """
import socket, json
res = {"ifaces": [n for _, n in socket.if_nameindex()]}
for target in [("1.1.1.1", 80), ("10.0.0.1", 80), ("127.0.0.1", 8090)]:
    s = socket.socket(); s.settimeout(2)
    try:
        s.connect(target); res[str(target)] = "CONNECTED"
    except OSError as e:
        res[str(target)] = e.errno
try:
    socket.gethostbyname("example.com"); res["dns"] = "RESOLVED"
except OSError as e:
    res["dns"] = "failed"
import fcntl, struct
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
flags = struct.unpack("H", fcntl.ioctl(s.fileno(), 0x8913,
                      struct.pack("256s", b"lo"))[16:18])[0]
res["lo_up"] = bool(flags & 1)
print(json.dumps(res))
""")
    assert out["status"] == "SUCCEEDED", out
    res = json.loads(out["stdout"])
    assert res["ifaces"] == ["lo"] and res["lo_up"] is False
    assert all(v != "CONNECTED" for k, v in res.items() if k.startswith("("))
    assert res["dns"] == "failed"


# --- A-22: filesystem and environment -----------------------------------------

def test_a22_filesystem_and_environment(runner_url):
    out = run(runner_url, """
import os, json
res = {p: os.path.exists(p) for p in [
    "/opt/workspace/runner.py", "/work", "/etc/passwd", "/proc/self",
    "/root", "/home", "/var", "/sys"]}
for target in ["/in/new.txt", "/in/data.csv", "/usr/x", "/code/x", "/x"]:
    try:
        open(target, "w").write("x"); res[target] = "WRITTEN"
    except OSError as e:
        res[target] = e.errno
open("/tmp/t", "w").write("ok"); open("/out/o.txt", "w").write("ok")
res["env"] = sorted(os.environ)
res["uid"] = os.getuid()
print(json.dumps(res))
""", inputs=[("data.csv", b"a,b\n1,2\n")], outputs=["o.txt"])
    assert out["status"] == "SUCCEEDED", out
    res = json.loads(out["stdout"])
    assert not any(res[p] for p in [
        "/opt/workspace/runner.py", "/work", "/etc/passwd", "/proc/self",
        "/root", "/home", "/var", "/sys"])
    assert all(res[t] != "WRITTEN" for t in [
        "/in/new.txt", "/in/data.csv", "/usr/x", "/code/x", "/x"])
    assert res["env"] == sorted(["PATH", "HOME", "LANG", "MPLBACKEND",
                                 "MPLCONFIGDIR", "OPENBLAS_NUM_THREADS",
                                 "OMP_NUM_THREADS", "MKL_NUM_THREADS"])
    assert res["uid"] == 65534
    assert [o["name"] for o in out["outputs"]] == ["o.txt"]


# --- A-23: limits ---------------------------------------------------------------

@pytest.mark.parametrize("code,limits,status,limit", [
    ("import time\ntime.sleep(30)", {"wall_time_s": 3},
     "TIMED_OUT", "wall_time"),
    ("while True: pass", {"cpu_time_s": 2, "wall_time_s": 20},
     "TIMED_OUT", "cpu_time"),
    ("x = bytearray(2 * 1024 ** 3)", {"memory_mib": 256},
     "FAILED", "memory"),
    ("import os, time\nfor i in range(100):\n    if os.fork() == 0:\n"
     "        time.sleep(5); os._exit(0)", {"processes": 8},
     "FAILED", "processes"),
    ("open('/out/big.bin', 'wb').write(b'x' * 20 * 1024 ** 2)",
     {"output_mib": 5}, "FAILED", "output"),
], ids=["wall_time", "cpu_time", "memory", "processes", "output"])
def test_a23_each_limit_stops_the_run_and_registers_nothing(
        runner_url, code, limits, status, limit):
    out = run(runner_url, code + "\nopen('/out/r.txt', 'w').write('x')",
              limits=limits, outputs=["r.txt", "big.bin"])
    assert (out["status"], out["limit"]) == (status, limit), out
    assert out["outputs"] == []


# --- A-24: runs share nothing ---------------------------------------------------

def test_a24_consecutive_runs_share_no_file_or_process(runner_url):
    first = run(runner_url, """
import os, subprocess
open('/tmp/marker', 'w').write('1')
open('/out/left.txt', 'w').write('1')
subprocess.Popen(['/usr/local/bin/python3', '-c',
                  'import time; time.sleep(60)'], start_new_session=True)
print(os.getpid())
""", outputs=[])
    assert first["status"] == "SUCCEEDED", first
    second = run(runner_url, """
import os, json
print(json.dumps({"marker": os.path.exists('/tmp/marker'),
                  "out": os.listdir('/out'), "pid": os.getpid()}))
""")
    res = json.loads(second["stdout"])
    assert res == {"marker": False, "out": [], "pid": res["pid"]}


def test_runner_reports_its_runtime_digest(runner_url):
    with urllib.request.urlopen(runner_url + "/health", timeout=5) as r:
        digest = json.load(r)["runtime_digest"]
    assert len(digest) == 64 and digest != "unknown"


# --- A-29: only Core reaches the runner ------------------------------------------

def test_a29_runner_reachable_only_on_its_internal_network():
    tag = uuid.uuid4().hex[:8]
    net, runner_name = f"ws-int-{tag}", f"ws-net-{tag}"
    probe = ("import sys, urllib.request\n"
             "try:\n"
             "    urllib.request.urlopen(sys.argv[1], timeout=3)\n"
             "    print('REACHED')\n"
             "except Exception as e:\n"
             "    print('BLOCKED', type(e).__name__)\n")
    _docker("network", "create", "--internal", net)
    try:
        _docker("run", "-d", "--name", runner_name, "--network", net,
                "--network-alias", "workspace", *RUN_OPTS, IMAGE)
        time.sleep(2)
        url = "http://workspace:8090/health"
        core_like = _docker("run", "--rm", "--network", net, PROBE_IMAGE,
                            "python3", "-c", probe, url, timeout=60)
        other = _docker("run", "--rm", PROBE_IMAGE, "python3", "-c", probe,
                        url, timeout=60)
        egress = _docker("exec", runner_name, "python3", "-c", probe,
                         "http://1.1.1.1/", timeout=60)
        assert core_like.stdout.startswith("REACHED"), core_like.stdout
        assert other.stdout.startswith("BLOCKED"), other.stdout
        assert egress.stdout.startswith("BLOCKED"), egress.stdout
    finally:
        _docker("rm", "-f", runner_name, check=False)
        _docker("network", "rm", net, check=False)


# --- the container's seccomp profile -------------------------------------------

def test_profile_is_docker_default_plus_one_nsjail_rule():
    profile = json.loads(SECCOMP.read_text(encoding="utf-8"))
    assert profile["defaultAction"] == "SCMP_ACT_ERRNO"
    added = profile["syscalls"][-1]
    assert sorted(added["names"]) == [
        "clone", "mount", "pivot_root", "sethostname", "umount2"]
    assert added["action"] == "SCMP_ACT_ALLOW" and "args" not in added
    assert "includes" not in added and "excludes" not in added
    # Nothing else is allowed unconditionally that Docker gates.
    for rule in profile["syscalls"][:-1]:
        assert not ({"unshare", "setns", "pivot_root"} & set(rule["names"])
                    and rule["action"] == "SCMP_ACT_ALLOW"
                    and not rule.get("includes"))


def test_runner_process_outside_the_jail_cannot_unshare_or_mount():
    name = f"ws-sc-{uuid.uuid4().hex[:8]}"
    _docker("run", "-d", "--name", name, *RUN_OPTS, IMAGE)
    try:
        probe = ("import ctypes, os\n"
                 "libc = ctypes.CDLL(None, use_errno=True)\n"
                 "print(libc.unshare(0x10000000), ctypes.get_errno())\n"
                 "print(libc.mount(b'none', b'/tmp', b'tmpfs', 0, None),"
                 " ctypes.get_errno())\n")
        out = _docker("exec", name, "python3", "-c", probe).stdout.split()
        # Both refused (EPERM 1): without capabilities Docker's own rules
        # still apply to the runner; only nsjail's user namespace grants
        # the capabilities its calls need.
        assert out == ["-1", "1", "-1", "1"], out
    finally:
        _docker("rm", "-f", name, check=False)
