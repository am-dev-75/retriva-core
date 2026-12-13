# SPDX-License-Identifier: Apache-2.0
"""Spec 053 §11 (acceptance A-35 at the Core level): readiness of the
data capabilities in /api/v2/capabilities."""

from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from retriva.data_access.readiness import data_capabilities


def _settings(dq=False, ws=False, url=""):
    return SimpleNamespace(data_query_enabled=dq, workspace_enabled=ws,
                           workspace_runner_url=url)


class Svc:
    def __init__(self, **status):
        self._status = {"reader_configured": True, "validated": True,
                        "valid_views": 11, "invalid_views": [], **status}
        self.calls = 0

    def status(self):
        self.calls += 1
        return self._status


def test_both_off_contacts_nothing():
    svc = Svc()

    def runner(url):
        raise AssertionError("the runner must not be contacted")
    assert data_capabilities(_settings(), svc, runner) == {
        "data_query": "disabled", "workspace": "disabled",
        "valid_views": None}
    assert svc.calls == 0


def test_both_on_and_healthy():
    out = data_capabilities(_settings(True, True, "http://ws:8090"), Svc(),
                            lambda url: url == "http://ws:8090")
    assert out == {"data_query": "enabled", "workspace": "enabled",
                   "valid_views": 11}


def test_degraded_states():
    no_reader = data_capabilities(_settings(True), Svc(
        reader_configured=False), None)
    assert no_reader["data_query"] == "degraded"
    no_views = data_capabilities(_settings(True), Svc(
        valid_views=0, invalid_views=["crm.import_rows"]), None)
    assert no_views == {"data_query": "degraded", "workspace": "disabled",
                        "valid_views": 0,
                        "invalid_views": ["crm.import_rows"]}

    class Broken:
        def status(self):
            raise RuntimeError("db down")
    assert data_capabilities(_settings(True), Broken(), None)[
        "data_query"] == "degraded"
    assert data_capabilities(_settings(ws=True, url="http://ws:8090"),
                             None, lambda url: False)["workspace"] == \
        "degraded"
    # No runner URL: degraded without a network call.
    assert data_capabilities(_settings(ws=True), None, None)[
        "workspace"] == "degraded"


def test_capabilities_route_carries_the_object(monkeypatch):
    from retriva.config import settings
    from retriva.ingestion_api.routers import v2_discovery
    monkeypatch.setattr(settings, "data_query_enabled", False)
    monkeypatch.setattr(settings, "workspace_enabled", False)
    app = FastAPI()
    app.include_router(v2_discovery.router)
    body = TestClient(app).get("/api/v2/capabilities").json()
    assert body["data_capabilities"] == {
        "data_query": "disabled", "workspace": "disabled",
        "valid_views": None, "invalid_views": None}
    assert "knowledge_metadata" in body


def test_capabilities_route_carries_write_readiness(monkeypatch):
    """Spec 056: the write keys reach the client when enabled."""
    from types import SimpleNamespace

    from retriva.config import settings
    from retriva.data_access import write_service
    from retriva.ingestion_api.routers import v2_discovery
    monkeypatch.setattr(settings, "data_query_enabled", False)
    monkeypatch.setattr(settings, "workspace_enabled", False)
    monkeypatch.setattr(settings, "data_write_enabled", True)
    monkeypatch.setattr(write_service, "get_write_service",
                        lambda: SimpleNamespace(status=lambda: {
                            "writer_configured": True, "validated": True,
                            "valid_tables": 7, "invalid_tables": {}}))
    app = FastAPI()
    app.include_router(v2_discovery.router)
    body = TestClient(app).get("/api/v2/capabilities").json()
    assert body["data_capabilities"]["data_write"] == "enabled"
    assert body["data_capabilities"]["valid_writable_tables"] == 7

