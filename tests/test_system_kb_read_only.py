"""Spec 051 Phase 1 (§8, ADR-050): the system product-guide KB is read-only
over HTTP, with no override, and its identity is reserved.

The operator path (registry-level creation, as the in-container command
will do) is used to create the system KB; every HTTP mutation must then
refuse it.  Qdrant is mocked; no ingestion runs.
"""

from __future__ import annotations

import io
import json
import os
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import retriva.ingestion.chunker              # noqa: F401
import retriva.ingestion.html_parser          # noqa: F401
import retriva.ingestion.parser_router        # noqa: F401
import retriva.ingestion.tika_client          # noqa: F401
import retriva.ingestion.ocrmypdf_preprocessor  # noqa: F401
import retriva.ingestion.docling_parser       # noqa: F401

from retriva.domain.kb import (
    SYSTEM_KB_ID,
    SYSTEM_KB_NAME,
    KBRegistry,
    is_system_kb,
)
from retriva.ingestion_api import system_kb

SYSTEM_SETTINGS = {"system": True, "managed_by": "operator",
                   "guide_version": "1.10.0", "edition_digest": "0" * 64}
OVERRIDE_ATTEMPT = {"X-Retriva-Operator-Token": "anything",
                    "X-Retriva-Principal-Roles": "admin",
                    "Authorization": "Bearer admin"}


@pytest.fixture(autouse=True)
def mock_qdrant_startup():
    with patch("retriva.ingestion_api.main.get_client"), \
         patch("retriva.ingestion_api.main.init_collection"), \
         patch("retriva.ingestion_api.routers.v2_kbs.delete_chunks_by_kb_id",
               return_value=0):
        yield


@pytest.fixture(autouse=True)
def isolated_registry():
    from retriva.infrastructure import registry_db as _mod
    saved = _mod._default_db
    tmp = tempfile.mkdtemp(prefix="retriva-syskb-")
    _mod._default_db = _mod.RegistryDB(db_path=os.path.join(tmp, "registry.db"))
    try:
        yield
    finally:
        _mod._default_db = saved


@pytest.fixture
def client():
    from retriva.ingestion_api.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def system(client):
    """The operator path: registry-level creation (no HTTP route)."""
    return KBRegistry().create(kb_id=SYSTEM_KB_ID, name=SYSTEM_KB_NAME,
                               description="Guide", settings=SYSTEM_SETTINGS)


def _assert_read_only(resp):
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["code"] == "system_kb_read_only"


# ---------------------------------------------------------------------------
# Reserved identity (§8; acceptance A.3)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("body", [
    {"kb_id": SYSTEM_KB_ID, "name": "Anything"},
    {"name": SYSTEM_KB_NAME},
    {"name": "Retriva Product Guide"},      # slugifies to the reserved id
])
def test_reserved_identity_cannot_be_created(client, body):
    resp = client.post("/api/v2/kbs", json=body)
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "reserved_kb_identity"


@pytest.mark.parametrize("key", ["system", "managed_by", "guide_version",
                                 "edition_digest"])
def test_reserved_settings_cannot_be_set(client, key):
    resp = client.post("/api/v2/kbs", json={"kb_id": "eng", "name": "Eng",
                                           "settings": {key: True}})
    assert resp.status_code == 422
    client.post("/api/v2/kbs", json={"kb_id": "eng", "name": "Eng"})
    resp = client.patch("/api/v2/kbs/eng", json={"settings": {key: True}})
    assert resp.status_code == 422
    resp = client.patch("/api/v2/kbs/eng", json={"name": SYSTEM_KB_NAME})
    assert resp.status_code == 409


def test_is_system_kb():
    assert is_system_kb(SimpleNamespace(kb_id=SYSTEM_KB_ID, settings={}))
    assert is_system_kb(SimpleNamespace(kb_id="x", settings={"system": True}))
    assert not is_system_kb(SimpleNamespace(kb_id="x", settings={}))


# ---------------------------------------------------------------------------
# KB mutations (acceptance A.1, A.2)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("headers", [{}, OVERRIDE_ATTEMPT])
def test_system_kb_cannot_be_patched_or_deleted(client, system, headers):
    _assert_read_only(client.patch(f"/api/v2/kbs/{SYSTEM_KB_ID}",
                                   json={"description": "x"}, headers=headers))
    _assert_read_only(client.delete(f"/api/v2/kbs/{SYSTEM_KB_ID}",
                                    headers=headers))
    rec = KBRegistry().get(SYSTEM_KB_ID)
    assert rec.description == "Guide" and rec.settings == SYSTEM_SETTINGS


# ---------------------------------------------------------------------------
# Document ingestion (acceptance A.1): by kb_id and by user_metadata.kb_ids
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("headers", [{}, OVERRIDE_ATTEMPT])
def test_ingest_into_system_kb_is_refused(client, system, headers):
    with patch("retriva.ingestion_api.durable_jobs.submit_document_job") as sub:
        _assert_read_only(client.post(
            "/api/v2/documents", headers=headers,
            json={"source_uri": "file:///x.txt", "kb_id": SYSTEM_KB_ID}))
        # Poisoning attempt: an ordinary KB, tagged with the guide's id.
        _assert_read_only(client.post(
            "/api/v2/documents", headers=headers,
            json={"source_uri": "file:///x.txt", "kb_id": "default",
                  "user_metadata": {"kb_ids": ["default", SYSTEM_KB_ID]}}))
        assert sub.call_count == 0


def test_upload_into_system_kb_is_refused(client, system):
    file = lambda: {"file": ("x.txt", io.BytesIO(b"hello"), "text/plain")}  # noqa: E731
    _assert_read_only(client.post(
        "/api/v2/documents/upload", files=file(),
        data={"source_path": "x.txt", "kb_id": SYSTEM_KB_ID}))
    _assert_read_only(client.post(
        "/api/v2/documents/upload", files=file(),
        data={"source_path": "x.txt",
              "user_metadata": json.dumps({"kb_ids": [SYSTEM_KB_ID]})}))


def test_mediawiki_into_system_kb_is_refused(client, system):
    _assert_read_only(client.post(
        "/api/v2/documents/mediawiki",
        json={"staged_dir": "/tmp/x", "kb_id": SYSTEM_KB_ID}))


def test_reserved_id_is_protected_even_before_provisioning(client):
    """The reserved id is refused even when the KB does not exist yet."""
    _assert_read_only(client.post(
        "/api/v2/documents", json={"source_uri": "file:///x.txt",
                                   "kb_id": "default",
                                   "user_metadata": {"kb_ids": [SYSTEM_KB_ID]}}))


# ---------------------------------------------------------------------------
# Document deletion (acceptance A.1)
# ---------------------------------------------------------------------------

def _qdrant_with_hit(hit: bool):
    qc = MagicMock()
    qc.scroll.return_value = ([object()] if hit else [], None)
    return qc


def test_deleting_a_guide_document_is_refused(client, system):
    qc = _qdrant_with_hit(True)
    with patch("retriva.indexing.qdrant_store.get_client", return_value=qc), \
         patch("retriva.ingestion_api.routers.v2_documents.delete_chunks_by_doc_id") as dele:
        _assert_read_only(client.delete("/api/v2/documents/doc-guide-1"))
        assert dele.call_count == 0


def test_deleting_an_ordinary_document_still_works(client, system):
    qc = _qdrant_with_hit(False)
    with patch("retriva.indexing.qdrant_store.get_client", return_value=qc), \
         patch("retriva.ingestion_api.routers.v2_documents.get_client", return_value=qc):
        resp = client.delete("/api/v2/documents/doc-ordinary-1")
    assert resp.status_code == 204


def test_bulk_metadata_delete_never_touches_the_guide(client, system):
    with patch("retriva.ingestion_api.routers.v2_documents.delete_chunks_by_metadata") as dele, \
         patch("retriva.ingestion_api.routers.v2_documents.get_client"):
        _assert_read_only(client.request(
            "DELETE", "/api/v2/documents/metadata/filter",
            json={"user_metadata_filter": {"kb_ids": SYSTEM_KB_ID}}))
        assert dele.call_count == 0
        resp = client.request(
            "DELETE", "/api/v2/documents/metadata/filter",
            json={"user_metadata_filter": {"department": "sales"}})
        assert resp.status_code == 204
        must_not = dele.call_args.kwargs["must_not"]
        keys = {c.key for c in must_not}
        assert keys == {"user_metadata.kb_ids", "user_metadata.kb_id", "kb_ids"}
        assert all(SYSTEM_KB_ID in c.match.any for c in must_not)


# ---------------------------------------------------------------------------
# Jobs (the operator's guide ingestion cannot be cancelled over HTTP)
# ---------------------------------------------------------------------------

def test_guide_ingestion_job_cannot_be_cancelled(client, system):
    job = SimpleNamespace(input_metadata={"kb_id": SYSTEM_KB_ID,
                                          "user_metadata": None})
    svc = MagicMock()
    svc.get_job.return_value = job
    with patch("retriva.ingestion_api.durable_jobs.jobs_service", return_value=svc), \
         patch("retriva.ingestion_api.durable_jobs.resolve_request_tenant",
               return_value="t1"), \
         patch("retriva.ingestion_api.routers.v2_jobs.resolve_request_tenant",
               return_value="t1", create=True):
        _assert_read_only(client.post("/api/v2/jobs/job-1/cancel"))
    assert svc.cancel.call_count == 0


# ---------------------------------------------------------------------------
# Reads are unchanged (acceptance A.4); ordinary KBs unaffected (A.6)
# ---------------------------------------------------------------------------

def test_reads_include_the_system_kb(client, system):
    with patch("retriva.ingestion_api.routers.v2_kbs._count_documents_for_kb",
               return_value=3):
        ids = [kb["kb_id"] for kb in client.get("/api/v2/kbs").json()["kbs"]]
        assert SYSTEM_KB_ID in ids
        resp = client.get(f"/api/v2/kbs/{SYSTEM_KB_ID}")
    assert resp.status_code == 200
    assert resp.json()["settings"]["system"] is True


def test_ordinary_kb_is_unaffected(client, system):
    assert client.post("/api/v2/kbs", json={"kb_id": "eng",
                                           "name": "Eng"}).status_code == 201
    assert client.patch("/api/v2/kbs/eng",
                        json={"description": "d"}).status_code == 200
    assert client.delete("/api/v2/kbs/eng").status_code == 204


def test_refusals_are_counted_by_route(client, system):
    before = system_kb.refusal_counts().get("kbs.delete", 0)
    client.delete(f"/api/v2/kbs/{SYSTEM_KB_ID}")
    assert system_kb.refusal_counts()["kbs.delete"] == before + 1


# ---------------------------------------------------------------------------
# Router-table coverage (acceptance A.5)
# ---------------------------------------------------------------------------

MUTATING = {"POST", "PATCH", "PUT", "DELETE"}
GUARDED_PREFIXES = ("/api/v2/kbs", "/api/v2/documents", "/api/v2/jobs")
#: Mutating-method routes that only read (query bodies).
READ_ONLY_POSTS = {("POST", "/api/v2/documents/filter"),
                   ("POST", "/api/v2/documents/search"),
                   ("POST", "/api/v2/retrieval/query")}
#: Mutating routes whose body carries user_metadata but that never write a
#: KB: artifact generation renders a file (``rendering/``) and stores no
#: chunk, so its metadata never reaches a KB (verified 2026-12-02).
# Spec 042: appending a chat message stores a snapshot of the person's
# KB selection (kb_ids); it never writes to a KB.
NOT_KB_WRITES = {("POST", "/api/v2/artifacts"),
                 ("POST", "/api/v2/chat-store/conversations/"
                          "{conversation_id}/user-messages")}
_KB_FIELDS = {"kb_id", "kb_ids", "user_metadata", "user_metadata_filter"}


def _iter_routes(app: FastAPI):
    """Every endpoint route, including those of included routers.  FastAPI
    0.141 keeps an included router as one ``_IncludedRouter`` entry whose
    leaves come from ``effective_route_contexts()``; older versions flatten
    them into ``APIRoute`` objects."""
    for route in app.routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "effective_route_contexts"):
            yield from route.effective_route_contexts()


def _body_fields(route) -> set:
    names = set()
    body = route.body_field
    if body is not None:
        annotation = getattr(body.field_info, "annotation", None) or body.type_
        names |= set(getattr(annotation, "model_fields", {}) or {})
        names.add(body.name)
    for param in route.dependant.body_params:
        names.add(param.name)
    return names


def unguarded_mutations(app: FastAPI) -> list:
    """Mutation routes that can name a KB or its documents but carry no
    system-KB guard."""
    missing = []
    for route in _iter_routes(app):
        for method in sorted(set(route.methods or ()) & MUTATING):
            if (method, route.path) in READ_ONLY_POSTS | NOT_KB_WRITES:
                continue
            relevant = (route.path.startswith(GUARDED_PREFIXES)
                        or bool(_body_fields(route) & _KB_FIELDS))
            if relevant and not getattr(route.endpoint,
                                        "__system_kb_guarded__", False):
                missing.append((method, route.path))
    return missing


EXPECTED_GUARDED = {
    ("POST", "/api/v2/kbs"), ("PATCH", "/api/v2/kbs/{kb_id}"),
    ("DELETE", "/api/v2/kbs/{kb_id}"), ("POST", "/api/v2/documents"),
    ("POST", "/api/v2/documents/mediawiki"),
    ("POST", "/api/v2/documents/upload"),
    ("DELETE", "/api/v2/documents/{doc_id}"),
    ("DELETE", "/api/v2/documents/metadata/filter"),
    ("POST", "/api/v2/jobs/{job_id}/cancel"),
}


def test_every_mutation_route_is_guarded(client):
    from retriva.ingestion_api.main import app
    guarded = {(m, r.path) for r in _iter_routes(app)
               for m in set(r.methods or ()) & MUTATING
               if getattr(r.endpoint, "__system_kb_guarded__", False)}
    # Non-vacuous: the check really sees the guarded routes.
    assert EXPECTED_GUARDED <= guarded
    assert unguarded_mutations(app) == []


def test_removing_a_guard_marker_is_caught(client, monkeypatch):
    from retriva.ingestion_api.main import app
    from retriva.ingestion_api.routers import v2_documents
    monkeypatch.setattr(v2_documents.delete_document_v2,
                        "__system_kb_guarded__", False)
    assert ("DELETE", "/api/v2/documents/{doc_id}") in unguarded_mutations(app)


def test_router_table_check_catches_an_unguarded_route():
    probe = FastAPI()

    @probe.delete("/api/v2/kbs/{kb_id}/purge")
    async def purge(kb_id: str):  # deliberately unguarded
        return None

    @probe.post("/api/v2/other")
    async def other(payload: dict):
        return None

    assert ("DELETE", "/api/v2/kbs/{kb_id}/purge") in unguarded_mutations(probe)
