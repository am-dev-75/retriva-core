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
