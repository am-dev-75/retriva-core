# SPDX-License-Identifier: Apache-2.0
"""Core workspace service (Spec 053 §7, architecture §4-§5; ADR-052).

Core is the only caller of the runner.  For one run it:

1. checks the request: the code size, the declared outputs (at most 5,
   safe names, attachment file types), and that every input is an
   attachment of THIS session (A-25) within the input limit, before
   the runner is called;
2. writes a ``data_access.workspace_runs`` row (RUNNING) with the code
   text and hash and the inputs with their hashes (A-28); without the
   row the run does not start;
3. sends the code and the input files to the runner, which executes
   them in a fresh sandbox and returns the declared outputs;
4. registers each returned output as a session attachment with
   ``origin = DERIVED`` and its provenance (I-8: inputs and hashes, run
   id, code hash, runtime digest); a run that failed or hit a limit
   registers nothing;
5. updates the row (never with stdout or stderr) and returns exit
   status, stdout and stderr excerpts and the new attachments.

A runner that cannot be reached gives ``UNAVAILABLE`` (A-31).
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import logging
import re
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

_log = logging.getLogger(__name__)

#: Characters (the pinned contract: code maxLength 100000).
MAX_CODE_CHARS = 100_000
MAX_INPUTS = 10
MAX_OUTPUTS = 5
OUTPUT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
#: Output file types: the ones session attachments accept.
OUTPUT_TYPES = {
    ".xlsx": "application/vnd.openxmlformats-officedocument."
             "spreadsheetml.sheet",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".md": "text/markdown",
}
_UNSAFE_INPUT_CHARS = re.compile(r"[^A-Za-z0-9._-]")

ERROR_STATUS = {
    "INVALID_REQUEST": 400,
    "INVALID_OUTPUT_NAME": 400,
    "INPUT_NOT_IN_SESSION": 404,
    "INPUT_TOO_LARGE": 413,
    "UNAVAILABLE": 503,
}


class WorkspaceError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)

    @property
    def http_status(self) -> int:
        return ERROR_STATUS.get(self.code, 400)

    def to_dict(self) -> Dict[str, Any]:
        return {"error_code": self.code, "message": self.message}


@dataclass(frozen=True)
class WorkspaceLimits:
    wall_time_s: int = 60
    cpu_time_s: int = 60
    memory_mib: int = 1024
    processes: int = 32
    output_mib: int = 50
    input_mib: int = 100

    def for_runner(self) -> Dict[str, int]:
        return {"wall_time_s": self.wall_time_s,
                "cpu_time_s": self.cpu_time_s,
                "memory_mib": self.memory_mib,
                "processes": self.processes,
                "output_mib": self.output_mib,
                "input_mib": self.input_mib}


def _input_name(filename: str, used: set) -> str:
    """A safe, unique /in name derived from the original file name:
    characters other than letters, digits, dot, dash and underscore
    become ``_`` (the Gateway tells the model the same rule)."""
    base = _UNSAFE_INPUT_CHARS.sub("_", Path(filename or "input").name)
    base = base.lstrip("._-")[:70] or "input"
    name, n = base, 1
    while name in used:
        stem, dot, ext = base.rpartition(".")
        name = (f"{stem}_{n}.{ext}" if dot and stem else f"{base}_{n}")
        n += 1
    used.add(name)
    return name


def table_shape(name: str, data: bytes) -> Optional[Dict[str, int]]:
    """Row and column counts for tables (§7.1); None when unknown."""
    ext = Path(name).suffix.lower()
    try:
        if ext == ".csv":
            reader = csv.reader(io.StringIO(data.decode("utf-8-sig")))
            header = next(reader, None)
            if header is None:
                return {"rows": 0, "columns": 0}
            return {"rows": sum(1 for _ in reader), "columns": len(header)}
        if ext == ".xlsx":
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(data), read_only=True)
            try:
                ws = wb.worksheets[0]
                rows = ws.max_row or 0
                return {"rows": max(rows - 1, 0),
                        "columns": ws.max_column or 0,
                        "sheets": len(wb.worksheets)}
            finally:
                wb.close()
    except Exception:  # noqa: BLE001 — a shape is a convenience
        return None
    return None


class HttpRunner:
    """The runner's HTTP API (internal network)."""

    def __init__(self, url: str, timeout_s: float) -> None:
        self._url = url.rstrip("/")
        self._timeout = timeout_s

    def __call__(self, body: Dict[str, Any]) -> Dict[str, Any]:
        if not self._url:
            raise WorkspaceError("UNAVAILABLE",
                                 "no workspace runner is configured")
        req = urllib.request.Request(
            self._url + "/run", data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            try:
                detail = json.load(exc)
            except ValueError:
                detail = {}
            code = detail.get("error_code")
            if code == "INPUT_TOO_LARGE":
                raise WorkspaceError("INPUT_TOO_LARGE",
                                     "the inputs exceed the limit")
            if code == "INVALID_REQUEST":
                raise WorkspaceError("INVALID_REQUEST",
                                     detail.get("message") or "invalid run")
            raise WorkspaceError("UNAVAILABLE",
                                 "the workspace runner failed")
        except (OSError, ValueError):
            raise WorkspaceError("UNAVAILABLE",
                                 "the workspace runner cannot be reached")


class WorkspaceService:
    def __init__(self, platform_settings, *, limits: WorkspaceLimits,
                 runner: Callable[[Dict[str, Any]], Dict[str, Any]],
                 get_attachment: Callable[[str, str], Any],
                 read_attachment: Callable[[Any], bytes],
                 save_attachment: Callable[..., Any],
                 connect=None) -> None:
        self._settings = platform_settings
        self._limits = limits
        self._runner = runner
        self._get = get_attachment
        self._read = read_attachment
        self._save = save_attachment
        self._connect_override = connect

    def _connect(self):
        if self._connect_override is not None:
            return self._connect_override("core")
        import psycopg2
        return psycopg2.connect(**self._settings.connection_kwargs("core"))

    # -- checks --------------------------------------------------------------

    @staticmethod
    def _check_outputs(outputs: Sequence[str],
                       working: Sequence[str] = ()) -> List[str]:
        # Spec 062 R-5: zero outputs are allowed (the program may only
        # print); user and working files share the cap.
        if not isinstance(outputs, (list, tuple)) \
                or not isinstance(working, (list, tuple)) \
                or len(outputs) + len(working) > MAX_OUTPUTS:
            raise WorkspaceError("INVALID_OUTPUT_NAME",
                                 f"declare at most {MAX_OUTPUTS} output "
                                 "files in all")
        names = list(outputs) + list(working)
        if len(set(names)) != len(names):
            raise WorkspaceError("INVALID_OUTPUT_NAME",
                                 "output names must be distinct")
        for name in names:
            if not isinstance(name, str) or not OUTPUT_NAME_RE.match(name) \
                    or Path(name).suffix.lower() not in OUTPUT_TYPES:
                raise WorkspaceError(
                    "INVALID_OUTPUT_NAME",
                    f"output '{name}' must be a plain file name ending in "
                    + ", ".join(sorted(OUTPUT_TYPES)))
        return names

    def _load_inputs(self, session_id: str, ids: Sequence[str]):
        if not isinstance(ids, (list, tuple)) or len(ids) > MAX_INPUTS:
            raise WorkspaceError("INVALID_REQUEST",
                                 f"at most {MAX_INPUTS} inputs")
        cap = self._limits.input_mib * 1024 * 1024
        used: set = set()
        loaded, total = [], 0
        for attachment_id in ids:
            record = (self._get(attachment_id, session_id)
                      if isinstance(attachment_id, str) else None)
            if record is None:
                # A-25: another session's file (or none) is refused
                # before the runner is called.
                raise WorkspaceError(
                    "INPUT_NOT_IN_SESSION",
                    f"attachment {attachment_id} is not in this session")
            total += int(record.size or 0)
            if total > cap:
                raise WorkspaceError("INPUT_TOO_LARGE",
                                     f"inputs exceed {self._limits.input_mib}"
                                     " MiB")
            data = self._read(record)
            loaded.append({"attachment_id": record.attachment_id,
                           "sha256": hashlib.sha256(data).hexdigest(),
                           "name": _input_name(record.original_filename,
                                               used),
                           "data": data})
        return loaded

    # -- run -------------------------------------------------------------------

    def run(self, *, tenant_id: str, principal: str, session_id: str,
            code: str, inputs: Sequence[str], outputs: Sequence[str],
            purpose: Optional[str] = None,
            correlation_id: Optional[str] = None,
            working_outputs: Sequence[str] = ()) -> Dict[str, Any]:
        if not session_id:
            raise WorkspaceError("INVALID_REQUEST", "a session is required")
        if not isinstance(code, str) or not code.strip() \
                or len(code) > MAX_CODE_CHARS:
            raise WorkspaceError("INVALID_REQUEST",
                                 f"code must be 1-{MAX_CODE_CHARS} characters")
        names = self._check_outputs(outputs, working_outputs)
        working = set(working_outputs)
        loaded = self._load_inputs(session_id, inputs)
        run_id = "w_" + uuid.uuid4().hex
        code_sha = hashlib.sha256(code.encode("utf-8")).hexdigest()
        input_refs = [{k: i[k] for k in ("attachment_id", "sha256", "name")}
                      for i in loaded]
        self._insert(run_id, tenant_id, principal, session_id,
                     correlation_id, purpose, code, code_sha, input_refs,
                     names)
        started = time.monotonic()
        try:
            result = self._runner({
                "code": code, "outputs": names,
                "limits": self._limits.for_runner(),
                "inputs": [{"name": i["name"], "content_b64":
                            base64.b64encode(i["data"]).decode("ascii")}
                           for i in loaded]})
        except WorkspaceError as exc:
            self._finish(run_id, tenant_id, status="UNAVAILABLE"
                         if exc.code == "UNAVAILABLE" else "FAILED",
                         limit=None, exit_code=None, outputs=[],
                         digest=None, started=started)
            raise
        status = result.get("status")
        if status not in ("SUCCEEDED", "FAILED", "TIMED_OUT"):
            status = "FAILED"
        limit = result.get("limit")
        digest = result.get("runtime_digest")
        registered: List[Dict[str, Any]] = []
        rejected: List[str] = []
        if status == "SUCCEEDED":
            registered, rejected = self._register(result.get("outputs") or [], names,
                                        session_id, principal, run_id,
                                        code_sha, digest, input_refs,
                                        working=working)
        self._finish(run_id, tenant_id, status=status, limit=limit,
                     exit_code=result.get("exit_code"),
                     outputs=[{k: o[k] for k in
                               ("name", "attachment_id", "sha256",
                                "size_bytes")}
                              for o in registered],
                     digest=digest, started=started)
        missing = [n for n in names
                   if n not in {o["name"] for o in registered}]
        out: Dict[str, Any] = {
            "workspace_run_id": run_id, "status": status, "limit": limit,
            # Where each input was placed: /in/<name>.
            "inputs": [{"attachment_id": i["attachment_id"],
                        "name": i["name"]} for i in input_refs],
            "exit_code": result.get("exit_code"),
            "stdout": result.get("stdout") or "",
            "stderr": result.get("stderr") or "",
            "outputs": [{k: v for k, v in o.items() if k != "sha256"}
                        for o in registered],
            "duration_ms": result.get("duration_ms"),
        }
        missing = [n for n in missing if n not in rejected]
        if status == "SUCCEEDED" and missing:
            out["missing_outputs"] = missing
        if rejected:
            out["rejected_outputs"] = rejected
        return out

    def _register(self, files, declared, session_id, principal, run_id,
                  code_sha, digest, input_refs, working=frozenset()):
        out: List[Dict[str, Any]] = []
        rejected: List[str] = []
        for item in files:
            name = item.get("name")
            if name not in declared:
                continue                      # A-26: undeclared ignored
            data = base64.b64decode(item.get("content_b64") or "")
            provenance = {
                "kind": "workspace", "workspace_run_id": run_id,
                "derived_from": [{"attachment_id": i["attachment_id"],
                                  "sha256": i["sha256"]}
                                 for i in input_refs],
                "code_sha256": code_sha, "image_digest": digest,
                # Spec 062 R-5: a file for the person, or a working file.
                "role": "WORKING" if name in working else "USER",
            }
            try:
                record = self._save(
                    session_id=session_id, filename=name,
                    media_type=OUTPUT_TYPES[Path(name).suffix.lower()],
                    content=data, owner=principal, origin="DERIVED",
                    provenance=provenance)
            except Exception as exc:  # noqa: BLE001 — e.g. a failed scan
                _log.warning("workspace output rejected: run_id=%s "
                             "error=%s", run_id, type(exc).__name__)
                rejected.append(name)
                continue
            entry = {"name": name, "attachment_id": record.attachment_id,
                     "sha256": hashlib.sha256(data).hexdigest(),
                     "size_bytes": len(data), "role": provenance["role"]}
            shape = table_shape(name, data)
            if shape:
                entry.update(shape)
            out.append(entry)
        return out, rejected

    # -- audit -----------------------------------------------------------------

    def _insert(self, run_id, tenant_id, principal, session_id,
                correlation_id, purpose, code, code_sha, input_refs,
                names) -> None:
        from retriva.infrastructure.postgres.tenant import set_tenant_context
        try:
            conn = self._connect()
            try:
                with conn:
                    with conn.cursor() as cur:
                        set_tenant_context(cur, tenant_id)
                        cur.execute(
                            "INSERT INTO data_access.workspace_runs "
                            "(run_id, tenant_id, principal, session_id, "
                            "correlation_id, purpose, code_text, "
                            "code_sha256, inputs, declared_outputs, status)"
                            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,"
                            "'RUNNING')",
                            (run_id, tenant_id, principal[:256],
                             session_id[:128],
                             (correlation_id or None)
                             and correlation_id[:128],
                             (purpose or None) and purpose[:200], code,
                             code_sha, json.dumps(input_refs), list(names)))
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            _log.error("workspace run record failed: run_id=%s error=%s",
                       run_id, type(exc).__name__)
            raise WorkspaceError("UNAVAILABLE", "the run could not be "
                                 "recorded, so it did not start") from None

    def _finish(self, run_id, tenant_id, *, status, limit, exit_code,
                outputs, digest, started) -> None:
        from retriva.infrastructure.postgres.tenant import set_tenant_context
        duration = int((time.monotonic() - started) * 1000)
        try:
            conn = self._connect()
            try:
                with conn:
                    with conn.cursor() as cur:
                        set_tenant_context(cur, tenant_id)
                        cur.execute(
                            "UPDATE data_access.workspace_runs SET "
                            "status=%s, limit_hit=%s, exit_code=%s, "
                            "outputs=%s, runtime_digest=%s, duration_ms=%s,"
                            " finished_at=now() WHERE run_id=%s",
                            (status, limit, exit_code, json.dumps(outputs),
                             digest, duration, run_id))
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 — the run already happened
            _log.error("workspace run update failed: run_id=%s error=%s",
                       run_id, type(exc).__name__)


_service: Optional[WorkspaceService] = None


def get_workspace_service() -> WorkspaceService:
    global _service
    if _service is None:
        from retriva.config import settings
        from retriva.infrastructure.postgres.config import (
            get_platform_settings,
        )
        from retriva.session.attachments import AttachmentService
        limits = WorkspaceLimits(
            wall_time_s=settings.workspace_wall_time_s,
            cpu_time_s=settings.workspace_cpu_time_s,
            memory_mib=settings.workspace_memory_mib,
            processes=settings.workspace_processes,
            output_mib=settings.workspace_output_mib,
            input_mib=settings.workspace_input_mib)
        attachments = AttachmentService()
        _service = WorkspaceService(
            get_platform_settings(), limits=limits,
            runner=HttpRunner(settings.workspace_runner_url,
                              timeout_s=limits.wall_time_s + 30),
            get_attachment=_usable_or_none(attachments),
            read_attachment=lambda r: attachments.file_path(r).read_bytes(),
            save_attachment=attachments.upload)
    return _service


def _usable_or_none(attachments):
    """Spec 042 R2-6: an expired attachment is refused like an absent
    one, before the runner is called."""
    from retriva.session.attachments import AttachmentExpiredError

    def get(attachment_id: str, session_id: str):
        try:
            return attachments.get_usable(attachment_id, session_id)
        except AttachmentExpiredError:
            return None
    return get


def reset_workspace_service() -> None:
    global _service
    _service = None
