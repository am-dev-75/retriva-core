# SPDX-License-Identifier: Apache-2.0
"""Spec 042 Phase 2 (Core side): the internal chat-store routes the
Gateway calls, over the real PostgreSQL store.  Synthetic turns only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

psycopg2 = pytest.importorskip("psycopg2")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from retriva.chat_history.api import router, set_chat_store  # noqa: E402
from retriva.chat_history.postgres import PostgresChatStore  # noqa: E402
from retriva.infrastructure.postgres.migrations import (  # noqa: E402
    load_provider_registry,
    upgrade as framework_upgrade,
)

DB = "retriva_pg_test_chat_api"
ALICE = {"X-Retriva-User": "alice"}
BOB = {"X-Retriva-User": "bob"}


@pytest.fixture(scope="module")
def chat_db(pg_platform_stack):
    settings = pg_platform_stack.fresh_database(DB)
    registry = load_provider_registry("")
    from retriva.chat_history.migrations import chat_provider
    registry.register_core_stream(chat_provider())
    framework_upgrade(registry, settings)
    return SimpleNamespace(settings=settings)


@pytest.fixture
def client(chat_db, monkeypatch):
    from retriva.config import settings
    from retriva.jobs.tenant import reset_tenant_resolver
    monkeypatch.setattr(settings, "chat_history_enabled", True)
    monkeypatch.setenv("RETRIVA_JOBS_DEFAULT_TENANT", "tenant-a")
    monkeypatch.setenv("RETRIVA_JOBS_TENANT_RESOLVER", "fixed")
    reset_tenant_resolver()
    set_chat_store(PostgresChatStore(chat_db.settings))
    app = FastAPI()
    app.include_router(router)
    try:
        yield TestClient(app)
    finally:
        set_chat_store(None)
        reset_tenant_resolver()


B = "/api/v2/chat-store"


def _conv(client, headers=ALICE):
    r = client.post(f"{B}/conversations", headers=headers, json={})
    assert r.status_code == 201, r.text
    return r.json()["conversation_id"]


def test_disabled_routes_answer_404(client, monkeypatch):
    from retriva.config import settings
    monkeypatch.setattr(settings, "chat_history_enabled", False)
    assert client.post(f"{B}/conversations", headers=ALICE,
                       json={}).status_code == 404
    assert client.get(f"{B}/retention-policy").status_code == 404


def test_principal_is_required(client):
    r = client.post(f"{B}/conversations", json={})
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "CHAT_AUTH_REQUIRED"


def test_full_turn_cycle_and_history(client):
    conv = _conv(client)
    u = client.post(f"{B}/conversations/{conv}/user-messages", headers=ALICE,
                    json={"content": "Mostrami Esempio Srl",
                          "idempotency_key": "turn-0000001",
                          "kb_ids": ["default"]})
    assert u.status_code == 201
    user = u.json()["message"]
    again = client.post(f"{B}/conversations/{conv}/user-messages",
                        headers=ALICE,
                        json={"content": "Mostrami Esempio Srl",
                              "idempotency_key": "turn-0000001"})
    assert again.status_code == 200 and again.json()["replayed"] is True
    p = client.post(f"{B}/conversations/{conv}/completions", headers=ALICE,
                    json={"user_message_id": user["message_id"]}).json()
    assert p["outcome"] == "created"
    aid = p["message"]["message_id"]
    f = client.post(f"{B}/conversations/{conv}/completions/{aid}/finalize",
                    headers=ALICE, json={
                        "content": "Esempio Srl ha 2 campagne.",
                        "turn_context": {"planes": ["data"]},
                        "tool_summaries": [{
                            "tool_name": "search_organization_directory",
                            "status": "ok", "count": 1,
                            "refs": [{"type": "organization",
                                      "id": "org_0123456789abcdef"}]}],
                        "refs": [{"resource_type": "organization",
                                  "resource_id": "org_0123456789abcdef"}]})
    assert f.status_code == 200, f.text
    msgs = client.get(f"{B}/conversations/{conv}/messages",
                      headers=ALICE).json()["items"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[1]["tool_summaries"][0]["count"] == 1
    h = client.get(f"{B}/conversations/{conv}/history-context",
                   headers=ALICE).json()
    assert [t["role"] for t in h["turns"]] == ["user", "assistant"]
    assert h["refs"] == [{"type": "organization",
                          "id": "org_0123456789abcdef"}]
    meta = client.get(f"{B}/conversations/{conv}", headers=ALICE).json()
    assert meta["title"] == "Mostrami Esempio Srl"


def test_other_principal_gets_opaque_404(client):
    conv = _conv(client)
    for method, path in (("get", f"/conversations/{conv}"),
                         ("get", f"/conversations/{conv}/messages"),
                         ("get", f"/conversations/{conv}/history-context"),
                         ("delete", f"/conversations/{conv}")):
        r = getattr(client, method)(B + path, headers=BOB)
        assert r.status_code == 404
        assert r.json()["detail"]["code"] == "CHAT_CONVERSATION_NOT_FOUND"


def test_list_paginates_with_cursor_and_hides_deleted(client):
    ids = [_conv(client, {"X-Retriva-User": "carol"}) for _ in range(3)]
    carol = {"X-Retriva-User": "carol"}
    page = client.get(f"{B}/conversations?limit=2", headers=carol).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    rest = client.get(f"{B}/conversations?limit=2&cursor="
                      f"{page['next_cursor']}", headers=carol).json()
    seen = [c["conversation_id"] for c in page["items"] + rest["items"]]
    assert sorted(seen) == sorted(ids)
    assert client.delete(f"{B}/conversations/{ids[0]}",
                         headers=carol).status_code == 202
    listed = client.get(f"{B}/conversations?limit=10", headers=carol).json()
    assert ids[0] not in [c["conversation_id"] for c in listed["items"]]
    gone = client.get(f"{B}/conversations/{ids[0]}/messages", headers=carol)
    assert gone.status_code == 410


def test_patch_rename_archive_and_conflict(client):
    conv = _conv(client)
    meta = client.get(f"{B}/conversations/{conv}", headers=ALICE).json()
    r = client.patch(f"{B}/conversations/{conv}", headers=ALICE, json={
        "title": "Duplicati", "title_set": True,
        "lifecycle_state": "archived",
        "expected_row_version": meta["row_version"]})
    assert r.status_code == 200
    assert r.json()["title"] == "Duplicati"
    assert r.json()["lifecycle_state"] == "archived"
    stale = client.patch(f"{B}/conversations/{conv}", headers=ALICE, json={
        "title": "x", "title_set": True,
        "expected_row_version": meta["row_version"]})
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "CHAT_STATE_CONFLICT"


def test_typed_errors(client):
    conv = _conv(client)
    big = client.post(f"{B}/conversations/{conv}/user-messages",
                      headers=ALICE, json={"content": "x" * 40000})
    assert big.status_code == 413
    assert big.json()["detail"]["code"] == "CHAT_MESSAGE_TOO_LARGE"
    bad_ref = client.post(f"{B}/conversations/{conv}/user-messages",
                          headers=ALICE, json={"content": "ok"}).json()
    p = client.post(f"{B}/conversations/{conv}/completions", headers=ALICE,
                    json={"user_message_id":
                          bad_ref["message"]["message_id"]}).json()
    r = client.post(f"{B}/conversations/{conv}/completions/"
                    f"{p['message']['message_id']}/finalize", headers=ALICE,
                    json={"content": "x", "refs": [{
                        "resource_type": "password",
                        "resource_id": "1"}]})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "CHAT_VALIDATION_ERROR"
    policy = client.get(f"{B}/retention-policy").json()
    assert policy["default_days"] == 90 and policy["purge_grace_days"] == 30
