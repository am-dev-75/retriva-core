# SPDX-License-Identifier: Apache-2.0
"""Spec 062 revision 1 (R-8): a removed conversation file loses its
content and keeps a DELETED record with its removal time."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from retriva.session import store as store_mod
from retriva.session.attachments import AttachmentService
from retriva.session.models import AttachmentRecord, AttachmentStatus

S = "sess-1"
A = "a" * 32


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setattr(store_mod.settings, "storage_path", str(tmp_path))
    monkeypatch.setattr(store_mod.SessionStore, "_instance", None)
    service = AttachmentService()
    path = service._base_dir / "x"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("name\nAcme\n")
    service._store.put_attachment(AttachmentRecord(
        attachment_id=A, session_id=S, original_filename="list.csv",
        media_type="text/csv", size=10, checksum="0" * 64,
        expiration_time="2099-01-01T00:00:00+00:00", storage_ref="x"))
    yield service, path
    store_mod.SessionStore._instance = None


def test_removal_deletes_content_and_keeps_a_record(svc):
    service, path = svc
    assert service.delete(A, S) is True
    assert not path.exists()
    # Every read path treats it as absent.
    assert service.get(A, S) is None
    assert service.get_usable(A, S) is None
    assert service.list(S) == []
    [kept] = service.list(S, include_deleted=True)
    assert kept.status is AttachmentStatus.DELETED
    assert kept.original_filename == "list.csv" and kept.removed_at
    # Removing it again finds nothing.
    assert service.delete(A, S) is False


def test_the_route_lists_removed_files_only_on_request(svc):
    from retriva.ingestion_api.routers import v2_sessions
    app = FastAPI()
    app.include_router(v2_sessions.router)
    client = TestClient(app)
    prefix = next(r.path for r in v2_sessions.router.routes
                  if r.path.endswith("/{session_id}/attachments")
                  ).replace("{session_id}", S)
    assert client.delete(f"{prefix}/{A}").status_code == 204
    assert client.get(prefix).json() == []
    [kept] = client.get(prefix + "?include_deleted=true").json()
    assert kept["status"] == "deleted" and kept["removed_at"]
    assert client.get(f"{prefix}/{A}").status_code == 404
    assert client.delete(f"{prefix}/{A}").status_code == 404
