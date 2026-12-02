# Copyright (C) 2026 Andrea Marson (am.dev.75@gmail.com)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Real ports for the product-guide command (Spec 051 §9).

They run inside the Core container, talk to the KB registry, the vector
store and the durable ingestion pipeline directly, and never use an HTTP
route (ADR-050: the system KB is read-only over HTTP with no override).
"""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Sequence

from retriva.domain.kb import (
    SYSTEM_KB_ID,
    SYSTEM_KB_NAME,
    KBNotFoundError,
    KBRegistry,
)
from retriva.product_guide.edition import BuiltPage
from retriva.product_guide.provision import KbState, Ports

SYSTEM_KB_DESCRIPTION = (
    "Guida ufficiale di Retriva e del CRM Assistant: come si usano, cosa "
    "significano stati e termini, cosa è disponibile in questa "
    "installazione. / Official guide to Retriva and the CRM Assistant.")
_TERMINAL = {"succeeded", "failed", "cancelled"}


def _storage_root() -> Path:
    from retriva.config import settings
    return Path(settings.storage_path) / "product-guide"


@contextmanager
def _collection(name: str) -> Iterator[None]:
    from retriva.indexing.qdrant_store import (_collection_name_ctx,
                                               set_collection_name)
    token = set_collection_name(name)
    try:
        yield
    finally:
        _collection_name_ctx.reset(token)


def default_tenant() -> Optional[str]:
    """The configured fixed tenant, or ``None`` when Core resolves tenants
    from a trusted gateway header (then ``--tenant`` is required)."""
    from retriva.jobs.config import JobsSettings
    settings = JobsSettings()
    if settings.tenant_resolver == "fixed":
        return settings.default_tenant or None
    return None


def list_collections() -> List[str]:
    from retriva.infrastructure.registry_db import get_registry_db
    with get_registry_db().connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT collection_name FROM knowledge_bases "
            "ORDER BY collection_name").fetchall()
    return [row[0] for row in rows]


def kb_state(collection: str) -> KbState:
    try:
        rec = KBRegistry().get(SYSTEM_KB_ID, collection_name=collection)
    except KBNotFoundError:
        return KbState(exists=False)
    settings = rec.settings or {}
    return KbState(exists=True, is_system=settings.get("system") is True,
                   guide_version=settings.get("guide_version"),
                   edition_digest=settings.get("edition_digest"))


def name_taken(collection: str) -> bool:
    reserved = SYSTEM_KB_NAME.casefold()
    return any(r.name.casefold() == reserved and r.kb_id != SYSTEM_KB_ID
               for r in KBRegistry().list(collection_name=collection))


def create_kb(collection: str) -> None:
    KBRegistry().create(
        kb_id=SYSTEM_KB_ID, name=SYSTEM_KB_NAME,
        description=SYSTEM_KB_DESCRIPTION,
        settings={"system": True, "managed_by": "operator"},
        collection_name=collection)


def set_markers(collection: str, guide_version: str, digest: str) -> None:
    registry = KBRegistry()
    rec = registry.get(SYSTEM_KB_ID, collection_name=collection)
    settings = dict(rec.settings or {})
    settings.update({"guide_version": guide_version,
                     "edition_digest": digest})
    registry.update(SYSTEM_KB_ID, settings=settings,
                    collection_name=collection)


def delete_kb(collection: str) -> None:
    from retriva.indexing.qdrant_store import (delete_chunks_by_kb_id,
                                               get_client)
    from retriva.ingestion.dedup import DeduplicationStore
    with _collection(collection):
        delete_chunks_by_kb_id(get_client(), SYSTEM_KB_ID)
        store = DeduplicationStore()
        if store.legacy_sync_enabled():
            store.delete_by_kb_id(SYSTEM_KB_ID)
    KBRegistry().delete(SYSTEM_KB_ID, collection_name=collection)


def stage_page(digest: str, page: BuiltPage) -> str:
    """Write the built page on the storage volume shared by Core and the
    worker; the edition digest in the path keeps editions apart."""
    path = (_storage_root() / "editions" / digest / page.language
            / f"{page.page_id}.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(page.text, encoding="utf-8")
    return str(path)


def submit_page(collection: str, tenant_id: str, page: BuiltPage,
                source_uri: str) -> str:
    from retriva.ingestion_api.durable_jobs import submit_document_job
    with _collection(collection):
        result = submit_document_job(
            tenant_id=tenant_id, source_uri=source_uri,
            content_type="text/markdown",
            user_metadata={"kb_ids": [SYSTEM_KB_ID],
                           "guide_page": page.ref,
                           "guide_language": page.language},
            parser_hint=None, kb_id=SYSTEM_KB_ID,
            collection_name=collection,
            logical_ref=f"retriva-guide/{page.ref}")
    return result.job.id


def wait_jobs(tenant_id: str, job_ids: Sequence[str], *,
              timeout_s: float = 1800.0,
              poll_s: float = 2.0) -> Dict[str, str]:
    from retriva.ingestion_api.durable_jobs import jobs_service
    service = jobs_service()
    pending = set(job_ids)
    statuses: Dict[str, str] = {}
    deadline = time.monotonic() + timeout_s
    while pending and time.monotonic() < deadline:
        for job_id in sorted(pending):
            job = service.get_job(tenant_id=tenant_id, job_id=job_id)
            value = getattr(job.status, "value", str(job.status))
            if value in _TERMINAL:
                statuses[job_id] = value
                pending.discard(job_id)
        if pending:
            time.sleep(poll_s)
    for job_id in pending:
        statuses[job_id] = "timeout"
    return statuses


def _guide_filter(extra=None):
    from qdrant_client.models import FieldCondition, Filter, MatchAny
    must = [FieldCondition(key="user_metadata.kb_ids",
                           match=MatchAny(any=[SYSTEM_KB_ID]))]
    return Filter(must=must + list(extra or []))


def present_pages(collection: str) -> set:
    from retriva.indexing.qdrant_store import get_client
    refs: set = set()
    offset = None
    client = get_client()
    while True:
        points, offset = client.scroll(
            collection_name=collection, scroll_filter=_guide_filter(),
            limit=256, offset=offset, with_payload=["user_metadata"],
            with_vectors=False)
        for point in points:
            ref = ((point.payload or {}).get("user_metadata") or {}).get(
                "guide_page")
            if ref:
                refs.add(ref)
        if offset is None:
            return refs


def delete_page(collection: str, ref: str) -> None:
    from qdrant_client.models import FieldCondition, MatchValue

    from retriva.indexing.qdrant_store import get_client
    get_client().delete(
        collection_name=collection,
        points_selector=_guide_filter([FieldCondition(
            key="user_metadata.guide_page", match=MatchValue(value=ref))]))


def write_evidence(record: dict) -> None:
    """Append one content-free record (Spec 051 §11)."""
    path = _storage_root() / "evidence" / "evidence.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")


def real_ports() -> Ports:
    return Ports(list_collections=list_collections, kb_state=kb_state,
                 name_taken=name_taken, create_kb=create_kb,
                 set_markers=set_markers, delete_kb=delete_kb,
                 stage_page=stage_page, submit_page=submit_page,
                 wait_jobs=wait_jobs, present_pages=present_pages,
                 delete_page=delete_page, write_evidence=write_evidence)
