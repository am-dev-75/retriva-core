# SPDX-License-Identifier: Apache-2.0
"""Spec 052 Phase 2 (Core side): the internal change-set routes the
gateway calls.  In-memory store, demo module, real routing and
validation."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from retriva.change_sets.api import router
from retriva.change_sets.operations import Operation, OperationRegistry
from retriva.change_sets.runtime import set_change_set_service
from retriva.change_sets.service import ChangeSetService, default_role_checker
from retriva.change_sets.store import InMemoryChangeSetStore

from test_change_sets import DemoModule, decl

USER = {"X-Retriva-User": "alice"}
BOB = {"X-Retriva-User": "bob"}


@pytest.fixture
def env(monkeypatch):
    from retriva.config import settings
    from retriva.jobs.tenant import reset_tenant_resolver
    monkeypatch.setattr(settings, "change_sets_enabled", True)
    monkeypatch.setenv("RETRIVA_JOBS_DEFAULT_TENANT", "tenant-a")
    monkeypatch.setenv("RETRIVA_JOBS_TENANT_RESOLVER", "fixed")
    reset_tenant_resolver()
    module = DemoModule()
    registry = OperationRegistry()
    registry.register(Operation(decl(), module.prepare, module.apply))
    registry.register(Operation(
        decl("demo.delete_value", destructive=True,
             reversibility="IRREVERSIBLE", title="Delete a value"),
        module.prepare, module.apply))
    grants = {"alice": {"*"}, "bob": set()}
    service = ChangeSetService(
        InMemoryChangeSetStore(), registry,
        lambda p, perm: default_role_checker(grants.get(p, set()))(p, perm))
    set_change_set_service(service)
    app = FastAPI()
    app.include_router(router)
    try:
        yield TestClient(app), module
    finally:
        set_change_set_service(None)
        reset_tenant_resolver()


def _propose(client, key="acme", op="demo.set_value", headers=USER,
             session="s1"):
    return client.post("/api/v2/change-sets/proposals", headers=headers,
                       json={"session_id": session, "operation_id": op,
                             "args": {"key": key, "value": "new.example"}})


def test_disabled_routes_answer_404(env, monkeypatch):
    from retriva.config import settings
    client, _ = env
    monkeypatch.setattr(settings, "change_sets_enabled", False)
    for method, path in [("get", "/api/v2/change-sets/operations"),
                         ("get", "/api/v2/change-sets/current?session_id=s"),
                         ("get", "/api/v2/change-sets"),
                         ("post", "/api/v2/change-sets/cs_x/discard")]:
        assert getattr(client, method)(path, headers=USER).status_code == 404
    assert _propose(client).status_code == 404


def test_operations_list_declarations(env):
    client, _ = env
    ops = client.get("/api/v2/change-sets/operations", headers=USER).json()
    assert {o["operation_id"] for o in ops} == {"demo.set_value",
                                                 "demo.delete_value"}
    assert ops[0]["params_schema"]["additionalProperties"] is False


def test_principal_is_required(env):
    client, _ = env
    resp = _propose(client, headers={})
    assert resp.status_code == 401
    assert resp.json()["detail"]["code"] == "principal_required"


def test_propose_then_commit(env):
    client, module = env
    resp = _propose(client)
    assert resp.status_code == 201
    cs = resp.json()["change_set"]
    assert module.writes == 0
    item = cs["items"][0]
    assert item["preview"]["after"] == "new.example"
    assert item["can_commit"] is True and item["result"] == "PENDING"
    current = client.get("/api/v2/change-sets/current?session_id=s1",
                         headers=USER).json()
    assert current["preview_hash"] == cs["preview_hash"]
    done = client.post(f"/api/v2/change-sets/{cs['change_set_id']}/commit",
                       headers=USER,
                       json={"preview_hash": cs["preview_hash"]})
    assert done.status_code == 200
    assert done.json()["status"] == "COMMITTED"
    assert module.writes == 1
    listed = client.get("/api/v2/change-sets", headers=USER).json()
    assert listed[0]["item_count"] == 1


def test_can_commit_is_per_viewer(env):
    client, _ = env
    _propose(client)
    seen_by_bob = client.get("/api/v2/change-sets/current?session_id=s1",
                             headers=BOB).json()
    assert seen_by_bob["items"][0]["can_commit"] is False


def test_errors_are_typed(env):
    client, _ = env
    amb = _propose(client, key="ambiguous")
    assert amb.status_code == 409
    assert amb.json()["detail"]["code"] == "target_ambiguous"
    assert len(amb.json()["detail"]["candidates"]) == 2
    bad = _propose(client, key="nowhere")
    assert bad.status_code == 422
    assert bad.json()["detail"]["code"] == "change_invalid"
    unknown = _propose(client, op="demo.nothing")
    assert unknown.json()["detail"]["code"] == "unknown_operation"
    cs = _propose(client).json()["change_set"]
    mismatch = client.post(
        f"/api/v2/change-sets/{cs['change_set_id']}/commit", headers=USER,
        json={"preview_hash": "0" * 64})
    assert mismatch.status_code == 409
    assert mismatch.json()["detail"]["code"] == "preview_hash_mismatch"
    missing = client.get("/api/v2/change-sets/cs_" + "0" * 32,
                         headers=USER)
    assert missing.status_code == 404
    assert client.get("/api/v2/change-sets/current?session_id=none",
                      headers=USER).status_code == 404


def test_commit_body_is_closed(env):
    client, _ = env
    cs = _propose(client).json()["change_set"]
    resp = client.post(f"/api/v2/change-sets/{cs['change_set_id']}/commit",
                       headers=USER, json={"preview_hash": cs["preview_hash"],
                                           "apply_now": True})
    assert resp.status_code == 422


def test_destructive_needs_the_named_target(env):
    client, module = env
    cs = _propose(client, op="demo.delete_value").json()["change_set"]
    assert cs["items"][0]["needs_target_confirmation"] is True
    url = f"/api/v2/change-sets/{cs['change_set_id']}/commit"
    resp = client.post(url, headers=USER,
                       json={"preview_hash": cs["preview_hash"]})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "target_confirmation_required"
    assert module.writes == 0
    ok = client.post(url, headers=USER,
                     json={"preview_hash": cs["preview_hash"],
                           "destructive_confirmation": ["acme"]})
    assert ok.json()["status"] == "COMMITTED"


def test_remove_item_and_discard(env):
    client, _ = env
    first = _propose(client).json()
    _propose(client, key="beta")
    cs_id = first["change_set"]["change_set_id"]
    resp = client.delete(
        f"/api/v2/change-sets/{cs_id}/items/{first['item_id']}",
        headers=USER)
    assert resp.status_code == 204
    gone = client.delete(
        f"/api/v2/change-sets/{cs_id}/items/{first['item_id']}",
        headers=USER)
    assert gone.status_code == 422
    out = client.post(f"/api/v2/change-sets/{cs_id}/discard", headers=USER)
    assert out.json()["status"] == "DISCARDED"


def test_empty_selection_is_refused(env):
    client, module = env
    cs = _propose(client).json()["change_set"]
    resp = client.post(f"/api/v2/change-sets/{cs['change_set_id']}/commit",
                       headers=USER, json={"preview_hash": cs["preview_hash"],
                                           "item_ids": []})
    assert resp.status_code == 422 and module.writes == 0


def test_core_app_mounts_the_routes():
    from retriva.ingestion_api.main import app
    paths = set(app.openapi()["paths"])   # included routers are nested
    assert "/api/v2/change-sets/{change_set_id}/commit" in paths
    assert "/api/v2/change-sets/proposals" in paths


def test_list_filters_by_conversation(env):
    """Spec 065 revision 1: the sets of one conversation."""
    client, _ = env
    a = _propose(client, session="s1").json()["change_set"]["change_set_id"]
    b = _propose(client, session="s2").json()["change_set"]["change_set_id"]
    every = client.get("/api/v2/change-sets", headers=USER).json()
    assert {s["change_set_id"] for s in every} == {a, b}
    only = client.get("/api/v2/change-sets?session_id=s2&limit=5",
                      headers=USER).json()
    assert [s["change_set_id"] for s in only] == [b]
