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
"""Read-only enforcement for the system product-guide KB (Spec 051 §8,
ADR-050).

Every HTTP route that can change a KB or its documents calls one of the
guards below.  There is NO override: no header, token or role makes the
system KB writable over HTTP.  Only the operator command, which runs inside
the Core container and talks to the registry and the ingestion pipeline
directly, changes it.

KB membership of a chunk lives in ``user_metadata.kb_ids`` (a list),
``user_metadata.kb_id`` (legacy) and the top-level ``kb_ids`` (Spec 028
native points), and ``user_metadata`` is client-supplied on ingestion.
The guards therefore inspect every KB id a request names, not only its
``kb_id`` field: otherwise a tenant upload tagged with the system KB id
would be served as product-guide content.

Endpoints carrying a guard are marked with :func:`guarded` so that a test
can enumerate the router table and fail when a mutation route has none.
"""

from __future__ import annotations

import threading
from collections import Counter
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

from fastapi import HTTPException, status

from retriva.domain.kb import (
    RESERVED_SETTINGS_KEYS,
    SYSTEM_KB_ID,
    SYSTEM_KB_NAME,
    is_system_kb,
    slugify,
)
from retriva.logger import get_logger

logger = get_logger(__name__)

READ_ONLY_CODE = "system_kb_read_only"
RESERVED_IDENTITY_CODE = "reserved_kb_identity"
RESERVED_SETTINGS_CODE = "reserved_kb_settings"
_READ_ONLY_MESSAGE = "The Retriva product guide is read-only."

_lock = threading.Lock()
_refusals: Counter = Counter()


def refusal_counts() -> Dict[str, int]:
    """``system_kb_read_only_refusals_total`` by route (in-process)."""
    with _lock:
        return dict(_refusals)


def guarded(endpoint: Callable) -> Callable:
    """Mark an endpoint whose body calls a system-KB guard."""
    endpoint.__system_kb_guarded__ = True
    return endpoint


def protected_kb_ids() -> Set[str]:
    """The reserved id plus every KB of the current collection the operator
    marked ``settings.system = true``."""
    ids = {SYSTEM_KB_ID}
    try:
        from retriva.domain.kb import KBRegistry
        ids |= {r.kb_id for r in KBRegistry().list() if is_system_kb(r)}
    except Exception as exc:  # noqa: BLE001 — the reserved id still applies
        logger.warning(f"system_kb_registry_unavailable reason={type(exc).__name__}")
    return ids


def kb_ids_named(kb_id: Optional[str] = None,
                 user_metadata: Optional[Dict[str, Any]] = None) -> List[str]:
    """Every KB id a request names: ``kb_id`` plus ``user_metadata.kb_ids``
    and ``user_metadata.kb_id``."""
    out: List[str] = []
    if kb_id:
        out.append(kb_id)
    meta = user_metadata or {}
    for key in ("kb_ids", "kb_id"):
        value = meta.get(key)
        if isinstance(value, str) and value:
            out.append(value)
        elif isinstance(value, list):
            out.extend(v for v in value if isinstance(v, str) and v)
    return out


def _refuse(route: str) -> None:
    with _lock:
        _refusals[route] += 1
    # Content-free: the route only (§33).
    logger.info(f"system_kb_read_only_refusal route={route}")
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": READ_ONLY_CODE, "message": _READ_ONLY_MESSAGE})


def refuse_if_targets_system_kb(route: str, kb_ids: Iterable[str]) -> None:
    """403 ``system_kb_read_only`` when any named KB is protected."""
    named = {k for k in kb_ids if k}
    if not named:
        return
    if named & protected_kb_ids():
        _refuse(route)


def refuse_reserved_identity(kb_id: Optional[str], name: Optional[str]) -> None:
    """409 ``reserved_kb_identity`` for the reserved id or name, also when
    the id would be derived from the name."""
    candidates = {kb_id} if kb_id else set()
    if name:
        try:
            candidates.add(slugify(name))
        except Exception:  # noqa: BLE001 — the registry reports bad names
            pass
    reserved_name = (name or "").strip().casefold() == SYSTEM_KB_NAME.casefold()
    if SYSTEM_KB_ID in candidates or reserved_name:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": RESERVED_IDENTITY_CODE,
                    "message": "This knowledge base name is reserved."})


def refuse_reserved_settings(settings: Optional[Dict[str, Any]]) -> None:
    """422 ``reserved_kb_settings`` when a request tries to set the keys
    only the operator writes."""
    if settings and RESERVED_SETTINGS_KEYS & set(settings):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": RESERVED_SETTINGS_CODE,
                    "message": "These settings are managed by the operator."})


def document_in_system_kb(doc_id: str) -> bool:
    """True when any chunk of ``doc_id`` belongs to a protected KB."""
    from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue

    from retriva.indexing.qdrant_store import get_client, get_collection_name

    ids = sorted(protected_kb_ids())
    hits, _ = get_client().scroll(
        collection_name=get_collection_name(),
        scroll_filter=Filter(
            must=[FieldCondition(key="doc_id", match=MatchValue(value=doc_id))],
            should=[
                FieldCondition(key="user_metadata.kb_ids", match=MatchAny(any=ids)),
                FieldCondition(key="user_metadata.kb_id", match=MatchAny(any=ids)),
                FieldCondition(key="kb_ids", match=MatchAny(any=ids)),
            ]),
        limit=1, with_payload=False, with_vectors=False)
    return bool(hits)


def refuse_if_system_document(route: str, doc_id: str) -> None:
    """403 ``system_kb_read_only`` when ``doc_id`` belongs to a protected
    KB."""
    if document_in_system_kb(doc_id):
        _refuse(route)


def system_kb_exclusions() -> list:
    """``must_not`` conditions that keep a bulk delete off protected KBs."""
    from qdrant_client.models import FieldCondition, MatchAny

    ids = sorted(protected_kb_ids())
    return [
        FieldCondition(key="user_metadata.kb_ids", match=MatchAny(any=ids)),
        FieldCondition(key="user_metadata.kb_id", match=MatchAny(any=ids)),
        FieldCondition(key="kb_ids", match=MatchAny(any=ids)),
    ]
