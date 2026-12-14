# SPDX-License-Identifier: Apache-2.0
"""Spec 053 §7 Core workspace service against a REAL PostgreSQL and the
real session attachment store (acceptance A-25, A-26, A-28, A-31, and
the Core side of A-30).  The runner is a recording stand-in, except in
the end-to-end test, which uses the real ``retriva-workspace`` image
when it is available.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import socket

import pytest

psycopg2 = pytest.importorskip("psycopg2")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from retriva.data_access.migrations import data_access_provider  # noqa: E402
from retriva.infrastructure.postgres import bootstrap as pg_bs  # noqa: E402
from retriva.infrastructure.postgres.migrations import (  # noqa: E402
    load_provider_registry,
    upgrade as framework_upgrade,
)
from retriva.ingestion_api.routers.v2_sessions import (  # noqa: E402
    _attachment_to_response,
)
from retriva.session import store as store_mod  # noqa: E402
from retriva.session.attachments import AttachmentService  # noqa: E402
from retriva.workspace import service as ws  # noqa: E402

DB = "retriva_pg_test_workspace"
T, T2 = "tenant-a", "tenant-b"
SESSION, OTHER = "sess-ws-1", "sess-ws-2"
STDOUT_MARKER = "stdout-marker-5b1e"      # must never be stored
STDERR_MARKER = "stderr-marker-77c2"
CSV = b"vat,name\nIT001,Acme Srl\nIT001,Acme S.p.A.\nIT002,Beta\n"


@pytest.fixture(scope="module")
def ws_db(pg_platform_stack):
    settings = pg_platform_stack.fresh_database(DB)
    pg_bs.bootstrap_platform(settings)
    registry = load_provider_registry("")
    registry.register_core_stream(data_access_provider())
    result = framework_upgrade(registry, settings)
    assert [a["version"] for a in
            result["core.data_access"][0]["applied"]] == [1, 2, 3]
    return settings


@pytest.fixture
def attachments(tmp_path, monkeypatch):
    monkeypatch.setattr(store_mod.settings, "storage_path", str(tmp_path))
    monkeypatch.setattr(store_mod.SessionStore, "_instance", None)
    # Parsing is not under test: any accepted type gets a parser name.
    monkeypatch.setattr(AttachmentService, "_select_parser",
                        staticmethod(lambda media, ext: "parser:test"))
    yield AttachmentService()
    store_mod.SessionStore._instance = None


def _upload(svc, session_id, name="rows.csv", data=CSV,
            media="text/csv"):
    return svc.upload(session_id=session_id, filename=name,
                      media_type=media, content=data, owner="user-1")


class FakeRunner:
    def __init__(self, result=None, error=None):
        self.calls = []
        self.result = result
        self.error = error

    def __call__(self, body):
        self.calls.append(body)
        if self.error:
            raise self.error
        return self.result


def _ok(outputs, digest="d" * 64):
    return {"status": "SUCCEEDED", "limit": None, "exit_code": 0,
            "stdout": STDOUT_MARKER, "stderr": STDERR_MARKER,
            "duration_ms": 12, "runtime_digest": digest,
            "outputs": [{"name": n, "size": len(d),
                         "content_b64": base64.b64encode(d).decode()}
                        for n, d in outputs]}


def _service(ws_db, attachments, runner, **limits):
    return ws.WorkspaceService(
        ws_db, limits=ws.WorkspaceLimits(**limits), runner=runner,
        get_attachment=attachments.get,
        read_attachment=lambda r: attachments.file_path(r).read_bytes(),
        save_attachment=attachments.upload)


def _rows(ws_db, tenant, run_id=None):
    conn = psycopg2.connect(**ws_db.connection_kwargs("core"))
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT set_config('app.current_tenant', %s, false)",
                        (tenant,))
            cur.execute(
                "SELECT row_to_json(r)::text FROM data_access.workspace_runs r"
                + (" WHERE run_id = %s" if run_id else ""),
                (run_id,) if run_id else None)
            return [json.loads(r[0]) for r in cur.fetchall()]
    finally:
        conn.close()


def _run(svc, inputs, outputs=("clean.csv",), code="print('hi')",
         tenant=T, session=SESSION):
    return svc.run(tenant_id=tenant, principal="user-1", session_id=session,
                   code=code, inputs=inputs, outputs=list(outputs),
                   purpose="dedupe", correlation_id="corr-1")


# --- A-26: declared outputs become DERIVED attachments with provenance ------

def test_a26_outputs_registered_as_derived_with_provenance(ws_db,
                                                           attachments):
    src = _upload(attachments, SESSION)
    clean = b"vat,name\nIT001,Acme Srl\nIT002,Beta\n"
    runner = FakeRunner(_ok([("clean.csv", clean), ("extra.csv", b"x")]))
    code = "import pandas as pd\nprint('hi')"
    out = _run(_service(ws_db, attachments, runner), [src.attachment_id],
               code=code)

    assert out["status"] == "SUCCEEDED"
    assert out["stdout"] == STDOUT_MARKER       # returned to the model
    [entry] = out["outputs"]                    # undeclared extra ignored
    assert (entry["name"], entry["size_bytes"], entry["rows"],
            entry["columns"]) == ("clean.csv", len(clean), 2, 2)
    # The runner got the code, the input bytes and the limits.
    [call] = runner.calls
    assert call["code"] == code and call["outputs"] == ["clean.csv"]
    assert base64.b64decode(call["inputs"][0]["content_b64"]) == CSV
    assert call["limits"]["wall_time_s"] == 60

    rec = attachments.get(entry["attachment_id"], SESSION)
    assert rec.origin == "DERIVED"
    assert attachments.file_path(rec).read_bytes() == clean
    assert rec.provenance == {
        "kind": "workspace", "workspace_run_id": out["workspace_run_id"],
        "derived_from": [{"attachment_id": src.attachment_id,
                          "sha256": hashlib.sha256(CSV).hexdigest()}],
        "code_sha256": hashlib.sha256(code.encode()).hexdigest(),
        "image_digest": "d" * 64, "role": "USER"}
    # The API record exposes the pinned derived fields.
    body = _attachment_to_response(rec)
    assert body["origin"] == "DERIVED"
    assert body["workspace_run_id"] == out["workspace_run_id"]
    assert body["derived_from"][0]["attachment_id"] == src.attachment_id
    assert body["image_digest"] == "d" * 64
    assert _attachment_to_response(src)["origin"] == "UPLOAD"
    assert "derived_from" not in _attachment_to_response(src)


def test_declared_output_not_produced_is_reported(ws_db, attachments):
    src = _upload(attachments, SESSION)
    out = _run(_service(ws_db, attachments, FakeRunner(_ok([]))),
               [src.attachment_id], outputs=["clean.csv"])
    assert out["status"] == "SUCCEEDED" and out["outputs"] == []
    assert out["missing_outputs"] == ["clean.csv"]


# --- A-28: one run record; no stdout or stderr ------------------------------

def test_a28_one_record_per_run_without_streams(ws_db, attachments):
    src = _upload(attachments, SESSION)
    code = "print('" + STDOUT_MARKER + "')"
    out = _run(_service(ws_db, attachments,
                        FakeRunner(_ok([("clean.csv", b"a\n1\n")]))),
               [src.attachment_id], code=code)
    [row] = _rows(ws_db, T, out["workspace_run_id"])
    assert row["status"] == "SUCCEEDED" and row["exit_code"] == 0
    assert row["code_text"] == code
    assert row["code_sha256"] == hashlib.sha256(code.encode()).hexdigest()
    assert row["inputs"] == [{"attachment_id": src.attachment_id,
                              "sha256": hashlib.sha256(CSV).hexdigest(),
                              "name": "rows.csv"}]
    assert row["declared_outputs"] == ["clean.csv"]
    assert row["outputs"][0]["attachment_id"] == \
        out["outputs"][0]["attachment_id"]
    assert (row["principal"], row["session_id"], row["correlation_id"],
            row["purpose"]) == ("user-1", SESSION, "corr-1", "dedupe")
    assert row["runtime_digest"] == "d" * 64 and row["finished_at"]
    # The code may print the marker; the record holds the code, never
    # the program's streams.
    stored = json.dumps({k: v for k, v in row.items() if k != "code_text"})
    assert STDOUT_MARKER not in stored and STDERR_MARKER not in stored
    assert "stdout" not in row and "stderr" not in row
    # Forced RLS: another tenant sees no row.
    assert _rows(ws_db, T2, out["workspace_run_id"]) == []


# --- limits: nothing is registered ------------------------------------------

def test_limit_hit_registers_nothing(ws_db, attachments):
    src = _upload(attachments, SESSION)
    result = dict(_ok([("clean.csv", b"partial")]), status="FAILED",
                  limit="memory", exit_code=1)
    out = _run(_service(ws_db, attachments, FakeRunner(result)),
               [src.attachment_id])
    assert (out["status"], out["limit"], out["outputs"]) == (
        "FAILED", "memory", [])
    assert [a.attachment_id for a in attachments.list(SESSION)] == [
        src.attachment_id]
    [row] = _rows(ws_db, T, out["workspace_run_id"])
    assert (row["status"], row["limit_hit"], row["outputs"]) == (
        "FAILED", "memory", [])


# --- A-25: inputs from another session --------------------------------------

def test_a25_other_session_input_refused_before_the_runner(ws_db,
                                                           attachments):
    mine = _upload(attachments, SESSION)
    theirs = _upload(attachments, OTHER)
    runner = FakeRunner(_ok([]))
    before = len(_rows(ws_db, T))
    with pytest.raises(ws.WorkspaceError) as info:
        _run(_service(ws_db, attachments, runner),
             [mine.attachment_id, theirs.attachment_id])
    assert info.value.code == "INPUT_NOT_IN_SESSION"
    assert info.value.http_status == 404
    assert runner.calls == []
    assert len(_rows(ws_db, T)) == before      # nothing recorded either


@pytest.mark.parametrize("outputs", [
    ["../x.csv"], ["a/b.csv"], [".hidden.csv"], ["chart.png"],
    ["a.csv", "a.csv"], [f"o{i}.csv" for i in range(6)]])
def test_invalid_outputs_refused_before_the_runner(ws_db, attachments,
                                                   outputs):
    runner = FakeRunner(_ok([]))
    with pytest.raises(ws.WorkspaceError) as info:
        _run(_service(ws_db, attachments, runner), [], outputs=outputs)
    assert info.value.code == "INVALID_OUTPUT_NAME"
    assert runner.calls == []


def test_inputs_over_the_limit_refused(ws_db, attachments):
    big = _upload(attachments, SESSION, data=b"x" * (1024 * 1024 + 10),
                  name="big.csv")
    runner = FakeRunner(_ok([]))
    with pytest.raises(ws.WorkspaceError) as info:
        _run(_service(ws_db, attachments, runner, input_mib=1),
             [big.attachment_id])
    assert info.value.code == "INPUT_TOO_LARGE" and runner.calls == []


def test_input_names_are_safe_and_unique(ws_db, attachments):
    a = _upload(attachments, SESSION, name="Export 2026 (v2).csv")
    b = _upload(attachments, SESSION, name="Export 2026 (v2).csv")
    runner = FakeRunner(_ok([]))
    _run(_service(ws_db, attachments, runner),
         [a.attachment_id, b.attachment_id])
    assert [i["name"] for i in runner.calls[0]["inputs"]] == [
        "Export_2026__v2_.csv", "Export_2026__v2__1.csv"]
    out = _run(_service(ws_db, attachments, FakeRunner(_ok([]))),
               [a.attachment_id])
    assert out["inputs"] == [{"attachment_id": a.attachment_id,
                              "name": "Export_2026__v2_.csv"}]


# --- A-31: runner down ------------------------------------------------------

def test_a31_runner_down_is_unavailable_and_recorded(ws_db, attachments):
    with socket.socket() as s:                   # a port nobody listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    src = _upload(attachments, SESSION)
    svc = _service(ws_db, attachments,
                   ws.HttpRunner(f"http://127.0.0.1:{port}", timeout_s=3))
    with pytest.raises(ws.WorkspaceError) as info:
        _run(svc, [src.attachment_id])
    assert info.value.code == "UNAVAILABLE" and info.value.http_status == 503
    rows = [r for r in _rows(ws_db, T) if r["status"] == "UNAVAILABLE"]
    assert rows and rows[-1]["outputs"] == []


def test_no_runner_configured_is_unavailable():
    with pytest.raises(ws.WorkspaceError) as info:
        ws.HttpRunner("", timeout_s=1)({"code": "1"})
    assert info.value.code == "UNAVAILABLE"


def test_unrecordable_run_does_not_start(attachments):
    class Broken:
        def connection_kwargs(self, role):
            return {"host": "127.0.0.1", "port": 1, "dbname": "x",
                    "user": "x", "password": "x", "connect_timeout": 1}
    src = _upload(attachments, SESSION)
    runner = FakeRunner(_ok([]))
    svc = ws.WorkspaceService(
        Broken(), limits=ws.WorkspaceLimits(), runner=runner,
        get_attachment=attachments.get,
        read_attachment=lambda r: attachments.file_path(r).read_bytes(),
        save_attachment=attachments.upload)
    with pytest.raises(ws.WorkspaceError) as info:
        _run(svc, [src.attachment_id])
    assert info.value.code == "UNAVAILABLE" and runner.calls == []


# --- A-30 (Core side): disabled route ---------------------------------------

def test_a30_route_is_absent_when_disabled(monkeypatch):
    from retriva.config import settings
    from retriva.workspace.api import router
    monkeypatch.setattr(settings, "workspace_enabled", False)
    app = FastAPI()
    app.include_router(router)
    resp = TestClient(app).post(
        "/api/v2/workspace/runs",
        json={"session_id": SESSION, "code": "1", "outputs": ["a.csv"]},
        headers={"X-Retriva-User": "user-1"})
    assert resp.status_code == 404


def test_route_maps_typed_errors(monkeypatch):
    from retriva.config import settings
    from retriva.workspace import api
    monkeypatch.setattr(settings, "workspace_enabled", True)

    class Svc:
        def run(self, **kw):
            raise ws.WorkspaceError("INPUT_NOT_IN_SESSION", "not here")
    monkeypatch.setattr(api, "get_workspace_service", lambda: Svc())
    monkeypatch.setattr(api, "_tenant", lambda request: T)
    app = FastAPI()
    app.include_router(api.router)
    resp = TestClient(app).post(
        "/api/v2/workspace/runs",
        json={"session_id": SESSION, "code": "1", "inputs": ["x"],
              "outputs": ["a.csv"]},
        headers={"X-Retriva-User": "user-1"})
    assert resp.status_code == 404
    assert resp.json() == {"error_code": "INPUT_NOT_IN_SESSION",
                           "message": "not here"}


# --- end to end with the real runner image ----------------------------------

def test_end_to_end_with_the_real_runner(ws_db, attachments):
    iso = pytest.importorskip("test_workspace_isolation")
    if not iso._available():
        pytest.skip("docker or the workspace image is unavailable")
    gen = iso.runner_url.__wrapped__()
    url = next(gen)
    try:
        src = _upload(attachments, SESSION)
        svc = _service(ws_db, attachments,
                       ws.HttpRunner(url, timeout_s=120))
        out = _run(svc, [src.attachment_id], outputs=["clean.xlsx"], code=(
            "import pandas as pd\n"
            "df = pd.read_csv('/in/rows.csv').drop_duplicates('vat')\n"
            "df.to_excel('/out/clean.xlsx', index=False)\n"
            "print(len(df))\n"))
        assert out["status"] == "SUCCEEDED", out
        assert out["stdout"].strip() == "2"
        [entry] = out["outputs"]
        assert (entry["rows"], entry["columns"]) == (2, 2)
        rec = attachments.get(entry["attachment_id"], SESSION)
        assert rec.origin == "DERIVED" and rec.media_type.endswith(".sheet")
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(attachments.file_path(rec)
                                      .read_bytes()))
        assert [c.value for c in wb.active[1]] == ["vat", "name"]
        assert len(rec.provenance["image_digest"]) == 64
    finally:
        gen.close()


# --- Spec 062 R-5: user and working files -----------------------------------------

def test_spec062_a_run_may_declare_no_output(ws_db, attachments):
    runner = FakeRunner(_ok([]))
    out = _run(_service(ws_db, attachments, runner), [], outputs=[])
    assert out["status"] == "SUCCEEDED" and out["outputs"] == []
    assert "missing_outputs" not in out
    assert runner.calls[0]["outputs"] == []


def test_spec062_working_outputs_are_stored_with_their_role(ws_db,
                                                            attachments):
    runner = FakeRunner(_ok([("result.csv", b"a\n1\n"),
                             ("b0.txt", b"UPDATE x SET y = 1")]))
    svc = _service(ws_db, attachments, runner)
    out = svc.run(tenant_id=T, principal="user-1", session_id=SESSION,
                  code="print(1)", inputs=[], outputs=["result.csv"],
                  working_outputs=["b0.txt"])
    assert runner.calls[0]["outputs"] == ["result.csv", "b0.txt"]
    roles = {o["name"]: o["role"] for o in out["outputs"]}
    assert roles == {"result.csv": "USER", "b0.txt": "WORKING"}
    listed = {r["original_filename"]: r.get("role") for r in
              (_attachment_to_response(a) for a in attachments.list(SESSION))}
    assert listed["b0.txt"] == "WORKING" and listed["result.csv"] == "USER"


@pytest.mark.parametrize("outputs, working", [
    (["a.csv"], ["a.csv"]),                                  # not distinct
    ([f"o{i}.csv" for i in range(3)], [f"w{i}.txt" for i in range(3)]),
    ([], ["../w.txt"]),
])
def test_spec062_working_outputs_are_checked_like_outputs(ws_db, attachments,
                                                          outputs, working):
    runner = FakeRunner(_ok([]))
    with pytest.raises(ws.WorkspaceError) as info:
        _service(ws_db, attachments, runner).run(
            tenant_id=T, principal="user-1", session_id=SESSION,
            code="print(1)", inputs=[], outputs=outputs,
            working_outputs=working)
    assert info.value.code == "INVALID_OUTPUT_NAME"
    assert runner.calls == []


def test_spec062_a_file_without_role_has_none_in_the_record(attachments):
    rec = _upload(attachments, SESSION)
    assert "role" not in _attachment_to_response(rec)      # page: USER


# --- Spec 062 R-6: the preview route -------------------------------------------

def _client():
    from retriva.ingestion_api.routers import v2_sessions
    app = FastAPI()
    app.include_router(v2_sessions.router)
    return TestClient(app)


def test_spec062_preview_is_session_scoped(attachments):
    rec = _upload(attachments, SESSION)
    prefix = v2_prefix()
    ok = _client().get(f"{prefix}/{SESSION}/attachments/"
                       f"{rec.attachment_id}/preview")
    assert ok.status_code == 200
    body = ok.json()
    assert body["kind"] == "table" and body["columns"] == ["vat", "name"]
    assert body["total_rows"] == 3 and body["truncated"] is False
    other = _client().get(f"{prefix}/{OTHER}/attachments/"
                          f"{rec.attachment_id}/preview")
    assert other.status_code == 404


def v2_prefix():
    from retriva.ingestion_api.routers import v2_sessions
    return v2_sessions.router.prefix
