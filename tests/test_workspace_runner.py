# SPDX-License-Identifier: Apache-2.0
"""Spec 053 §7.3: the workspace runner's pure logic (request checks, the
nsjail command, outcome classification, output collection).  No
container: the isolation itself is tested against the real image in
test_workspace_isolation.py."""

from __future__ import annotations

import base64
import importlib.util
import os
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "workspace_runner" / "runner.py"
_spec = importlib.util.spec_from_file_location("workspace_runner", _PATH)
runner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(runner)

LIMITS = dict(runner.DEFAULT_LIMITS)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


# --- request checks --------------------------------------------------------

def test_valid_request():
    code, inputs, outputs, limits = runner._validate({
        "code": "print(1)",
        "inputs": [{"name": "rows.csv", "content_b64": _b64(b"a\n")}],
        "outputs": ["clean.xlsx"], "limits": {"wall_time_s": 10}})
    assert inputs == [("rows.csv", b"a\n")]
    assert outputs == ["clean.xlsx"] and limits["wall_time_s"] == 10


@pytest.mark.parametrize("body", [
    {"code": ""},
    {"code": "x" * (runner.MAX_CODE + 1)},
    {"code": "1", "extra": 1},
    {"code": "1", "inputs": [{"name": "../x", "content_b64": ""}]},
    {"code": "1", "inputs": [{"name": ".hidden", "content_b64": ""}]},
    {"code": "1", "inputs": [{"name": "a", "content_b64": "!!"}]},
    {"code": "1", "inputs": [{"name": "a", "content_b64": ""},
                             {"name": "a", "content_b64": ""}]},
    {"code": "1", "outputs": ["a/b.csv"]},
    {"code": "1", "outputs": ["a.csv", "a.csv"]},
    {"code": "1", "outputs": [f"o{i}.csv" for i in range(6)]},
    {"code": "1", "limits": {"wall_time_s": 10000}},
    {"code": "1", "limits": {"network": 1}},
])
def test_invalid_requests_are_refused(body):
    with pytest.raises(runner.RunError):
        runner._validate(body)


def test_input_size_limit():
    with pytest.raises(runner.RunError) as info:
        runner._validate({"code": "1", "limits": {"input_mib": 1},
                          "inputs": [{"name": "a", "content_b64":
                                      _b64(b"x" * (1024 * 1024 + 1))}]})
    assert info.value.code == "INPUT_TOO_LARGE"


# --- the nsjail command ----------------------------------------------------

def test_command_mounts_only_what_the_code_needs(tmp_path):
    cmd = runner.nsjail_command(tmp_path, LIMITS)
    joined = " ".join(cmd)
    assert "--chroot" not in cmd                    # never the whole root
    assert "--iface_no_lo" in cmd and "--disable_proc" in cmd
    assert cmd[cmd.index("--user") + 1] == "65534"
    assert f"{tmp_path / 'in'}:/in" in cmd[cmd.index("-R", cmd.index(
        "--seccomp_policy")) :]
    assert cmd[cmd.index(f"{tmp_path / 'in'}:/in") - 1] == "-R"   # read-only
    assert cmd[cmd.index(f"{tmp_path / 'out'}:/out") - 1] == "-B"
    assert "--seccomp_policy" in cmd
    jail_args = cmd[:cmd.index("--")]
    mounts = {(a, jail_args[i + 1]) for i, a in enumerate(jail_args)
              if a in ("-R", "-B", "-m", "-s")}
    expected = {("-R", "/usr"), ("-R", "/lib"), ("-R", "/etc/ld.so.cache"),
                ("-s", "/usr/bin:/bin"),
                ("-R", f"{tmp_path / 'code'}:/code"),
                ("-R", f"{tmp_path / 'in'}:/in"),
                ("-B", f"{tmp_path / 'out'}:/out"),
                ("-m", "none:/tmp:tmpfs:size=134217728")}
    if Path("/lib64").exists():
        expected.add(("-R", "/lib64"))
    assert mounts == expected        # not the runner, not /work, not /etc
    assert "/opt/workspace/runner.py" not in joined
    env = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-E"]
    assert sorted(e.split("=")[0] for e in env) == sorted(runner.JAIL_ENV)
    assert cmd[-4:] == [runner.PYTHON, "-I", "-B", "/code/main.py"]


def test_command_applies_the_limits(tmp_path):
    limits = dict(LIMITS, wall_time_s=7, cpu_time_s=5, memory_mib=300,
                  processes=9, output_mib=11)
    cmd = runner.nsjail_command(tmp_path, limits)

    def opt(name):
        return cmd[cmd.index(name) + 1]
    assert (opt("--time_limit"), opt("--rlimit_cpu"), opt("--rlimit_as"),
            opt("--rlimit_nproc"), opt("--rlimit_fsize")) == (
        "7", "5", "300", "13", "11")


# --- outcome classification ------------------------------------------------

@pytest.mark.parametrize("rc,elapsed,stderr,log,killed,expected", [
    (0, 1.0, "", "", False, ("SUCCEEDED", None)),
    (1, 1.0, "ValueError: x", "", False, ("FAILED", None)),
    (137, 60.0, "", "", False, ("TIMED_OUT", "wall_time")),
    (None, 70.0, "", "", True, ("TIMED_OUT", "wall_time")),
    (137, 2.0, "", "", False, ("TIMED_OUT", "cpu_time")),
    (152, 2.0, "", "", False, ("TIMED_OUT", "cpu_time")),
    (153, 1.0, "", "", False, ("FAILED", "output")),
    (1, 1.0, "OSError: [Errno 27] File too large", "", False,
     ("FAILED", "output")),
    (1, 1.0, "MemoryError", "", False, ("FAILED", "memory")),
    (1, 1.0, "numpy... Unable to allocate 8.0 GiB", "", False,
     ("FAILED", "memory")),
    (1, 1.0, "BlockingIOError: [Errno 11] Resource temporarily "
     "unavailable", "", False, ("FAILED", "processes")),
])
def test_classify(rc, elapsed, stderr, log, killed, expected):
    assert runner.classify(rc, elapsed, LIMITS, stderr, log,
                           killed) == expected


# --- outputs ---------------------------------------------------------------

def test_only_declared_regular_files_are_returned(tmp_path):
    (tmp_path / "clean.xlsx").write_bytes(b"xlsx")
    (tmp_path / "undeclared.csv").write_bytes(b"nope")
    os.symlink("/etc/hostname", tmp_path / "link.csv")
    (tmp_path / "dir.csv").mkdir()
    out, limit = runner.collect_outputs(
        tmp_path, ["clean.xlsx", "link.csv", "dir.csv", "missing.csv"],
        1024)
    assert limit is None
    assert [(o["name"], o["size"]) for o in out] == [("clean.xlsx", 4)]
    assert base64.b64decode(out[0]["content_b64"]) == b"xlsx"


def test_output_total_cap_returns_nothing(tmp_path):
    (tmp_path / "a.csv").write_bytes(b"x" * 600)
    (tmp_path / "b.csv").write_bytes(b"x" * 600)
    assert runner.collect_outputs(tmp_path, ["a.csv", "b.csv"], 1000) == (
        [], "output")


def test_stream_head_is_capped(tmp_path):
    path = tmp_path / "stdout"
    path.write_bytes(b"x" * (runner.STREAM_CAP + 10))
    text = runner._head(path)
    assert text.endswith("[truncated]")
    assert len(text) == runner.STREAM_CAP + len("\n[truncated]")
