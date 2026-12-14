# SPDX-License-Identifier: Apache-2.0
"""Spec 042 R2-6: an attachment past its lifetime is listed as expired
and cannot be read by any path (download, parse, workspace)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from retriva.ingestion_api.routers import v2_sessions
from retriva.session import store as store_mod
from retriva.session.attachments import (
    AttachmentExpiredError, AttachmentService, is_expired,
)
from retriva.session.models import AttachmentRecord, AttachmentStatus
from retriva.workspace.service import _usable_or_none

PAST = "2020-01-01T00:00:00+00:00"
FUTURE = "2099-01-01T00:00:00+00:00"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(store_mod.settings, "storage_path", str(tmp_path))
    monkeypatch.setattr(store_mod.SessionStore, "_instance", None)
    s = store_mod.SessionStore()
    for ident, expires in (("a" * 32, PAST), ("b" * 32, FUTURE)):
        s.put_attachment(AttachmentRecord(
            attachment_id=ident, session_id="conv_" + "1" * 32,
            original_filename=f"{ident[0]}.csv", media_type="text/csv",
            size=3, checksum="0" * 64, expiration_time=expires,
            storage_ref=f"{ident}.csv"))
    yield s
    store_mod.SessionStore._instance = None


SESSION = "conv_" + "1" * 32


def _client():
    app = FastAPI()
    app.include_router(v2_sessions.router)
    return TestClient(app)


def test_is_expired_by_time_and_status(store):
    old = store.get_attachment("a" * 32, SESSION)
    new = store.get_attachment("b" * 32, SESSION)
    assert is_expired(old)
    assert not is_expired(new)
    assert is_expired(new.model_copy(update={"status": AttachmentStatus.EXPIRED}))


def test_list_marks_expired_and_keeps_both(store):
    body = _client().get(f"/api/v2/sessions/{SESSION}/attachments").json()
    assert {r["attachment_id"][0]: r["expired"] for r in body} == {
        "a": True, "b": False}


def test_download_and_parse_of_expired_are_refused(store):
    client = _client()
    for method, suffix in (("get", "content"), ("post", "parse")):
        resp = getattr(client, method)(
            f"/api/v2/sessions/{SESSION}/attachments/{'a' * 32}/{suffix}")
        assert resp.status_code == 410
        assert resp.json()["detail"]["code"] == "ATTACHMENT_EXPIRED"


def test_service_and_workspace_refuse_expired(store):
    service = AttachmentService(store=store)
    with pytest.raises(AttachmentExpiredError):
        service.get_usable("a" * 32, SESSION)
    with pytest.raises(AttachmentExpiredError):
        service.parse("a" * 32, SESSION)
    assert service.get_usable("b" * 32, SESSION) is not None
    get = _usable_or_none(service)
    assert get("a" * 32, SESSION) is None
    assert get("b" * 32, SESSION).attachment_id == "b" * 32
