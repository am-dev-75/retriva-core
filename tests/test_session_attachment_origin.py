# SPDX-License-Identifier: Apache-2.0
"""Spec 053 (architecture §5): the additive ``origin`` / ``provenance``
attachment fields, including an in-place upgrade of an existing store."""

from __future__ import annotations

import sqlite3

import pytest

from retriva.session import store as store_mod
from retriva.session.models import AttachmentRecord


@pytest.fixture
def fresh_store(tmp_path, monkeypatch):
    monkeypatch.setattr(store_mod.settings, "storage_path", str(tmp_path))
    monkeypatch.setattr(store_mod.SessionStore, "_instance", None)
    yield tmp_path
    store_mod.SessionStore._instance = None


def _record(**extra):
    return AttachmentRecord(
        attachment_id="a" * 32, session_id="sess-1",
        original_filename="dups.csv", media_type="text/csv", size=3,
        checksum="0" * 64, expiration_time="2099-01-01T00:00:00+00:00",
        storage_ref="x", **extra)


def test_default_origin_is_upload(fresh_store):
    s = store_mod.SessionStore()
    s.put_attachment(_record())
    got = s.get_attachment("a" * 32, "sess-1")
    assert got.origin == "UPLOAD"
    assert got.provenance is None


def test_derived_origin_and_provenance_round_trip(fresh_store):
    s = store_mod.SessionStore()
    prov = {"kind": "query", "query_id": "q_" + "1" * 32,
            "views": ["crm.import_rows"], "derived_from": []}
    s.put_attachment(_record(origin="DERIVED", provenance=prov))
    got = s.get_attachment("a" * 32, "sess-1")
    assert got.origin == "DERIVED"
    assert got.provenance == prov


def test_existing_store_gains_columns_and_old_rows_read_as_upload(
        fresh_store):
    db = fresh_store / "sessions.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE session_attachments (attachment_id TEXT PRIMARY KEY,"
        " session_id TEXT NOT NULL, original_filename TEXT NOT NULL,"
        " media_type TEXT NOT NULL, size INTEGER NOT NULL,"
        " checksum TEXT NOT NULL, upload_time TEXT NOT NULL,"
        " expiration_time TEXT NOT NULL, status TEXT NOT NULL,"
        " selected_parser TEXT, owner TEXT, storage_ref TEXT NOT NULL,"
        " failure_info TEXT, parsed_element_count INTEGER NOT NULL"
        " DEFAULT 0, parse_warnings TEXT NOT NULL DEFAULT '[]');"
        "INSERT INTO session_attachments VALUES ('" + "b" * 32 + "',"
        " 'sess-1', 'old.xlsx', 'application/vnd.ms-excel', 1, 'c',"
        " '2026-01-01', '2099-01-01', 'uploaded', NULL, NULL, 'r', NULL,"
        " 0, '[]');")
    conn.commit()
    conn.close()
    s = store_mod.SessionStore()
    cols = {r[1] for r in sqlite3.connect(db).execute(
        "PRAGMA table_info(session_attachments)")}
    assert {"origin", "provenance"} <= cols
    old = s.get_attachment("b" * 32, "sess-1")
    assert old.origin == "UPLOAD" and old.provenance is None
    # A second start is a no-op (idempotent column addition).
    store_mod.SessionStore._instance = None
    store_mod.SessionStore()


def test_api_record_exposes_the_derived_fields():
    from retriva.ingestion_api.routers.v2_sessions import (
        _attachment_to_response,
    )
    upload = _attachment_to_response(_record())
    assert upload["origin"] == "UPLOAD"
    assert not {"derived_from", "workspace_run_id", "query_id",
                "code_sha256", "image_digest"} & set(upload)
    prov = {"kind": "workspace", "workspace_run_id": "w_" + "2" * 32,
            "derived_from": [{"attachment_id": "b" * 32,
                              "sha256": "3" * 64}],
            "code_sha256": "4" * 64, "image_digest": "5" * 64,
            "internal": "not exposed"}
    body = _attachment_to_response(_record(origin="DERIVED",
                                           provenance=prov))
    assert body["origin"] == "DERIVED"
    assert {k: body[k] for k in ("workspace_run_id", "derived_from",
                                 "code_sha256", "image_digest")} == {
        k: prov[k] for k in ("workspace_run_id", "derived_from",
                             "code_sha256", "image_digest")}
    assert "internal" not in body and "query_id" not in body
    query = _attachment_to_response(_record(origin="DERIVED", provenance={
        "kind": "query", "query_id": "q_" + "6" * 32, "derived_from": []}))
    assert query["query_id"] == "q_" + "6" * 32


def test_download_route_is_session_scoped(fresh_store, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from retriva.ingestion_api.routers.v2_sessions import router
    from retriva.session.attachments import AttachmentService
    monkeypatch.setattr(AttachmentService, "_select_parser",
                        staticmethod(lambda media, ext: "parser:test"))
    rec = AttachmentService().upload(
        session_id="sess-1", filename='clean "v2".csv',
        media_type="text/csv", content=b"a,b\n1,2\n", owner="user-1",
        origin="DERIVED", provenance={"kind": "workspace"})
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    base = "/api/v2/sessions/{}/attachments/" + rec.attachment_id
    ok = client.get(base.format("sess-1") + "/content")
    assert ok.status_code == 200 and ok.content == b"a,b\n1,2\n"
    assert ok.headers["content-type"].startswith("text/csv")
    assert ok.headers["content-disposition"] == \
        'attachment; filename="clean _v2_.csv"'
    assert client.get(base.format("sess-2") + "/content").status_code == 404
