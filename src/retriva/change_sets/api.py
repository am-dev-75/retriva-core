# SPDX-License-Identifier: Apache-2.0
"""Core change-set routes (Spec 052 §7, §8; additive).

Called by the gateway only: the gateway's public API (openapi.yaml of
Spec 052) forwards the WebUI's requests here, and the assistant's propose
tools call ``POST /proposals``.  No route here applies a change except
``POST /{id}/commit``, which the gateway exposes only to an authenticated
person, never to the assistant.

The acting principal comes from the gateway-injected ``X-Retriva-User``
header (the trust model of the CRM Assistant's trusted principal); the
tenant from the Core tenant resolver.  With ``CHANGE_SETS_ENABLED`` off
every route answers 404 as if it did not exist.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from retriva.change_sets.domain import ChangeSet, preview_hash
from retriva.change_sets.operations import (
    PreparationInvalid,
    TargetAmbiguous,
)
from retriva.change_sets.runtime import get_change_set_service
from retriva.change_sets.service import (
    ChangeSetError,
    ChangeSetExpired,
    ChangeSetNotFound,
    ChangeSetNotOpen,
    PreviewHashMismatch,
    TargetConfirmationRequired,
    TooManyItems,
    UnknownItems,
)

PRINCIPAL_HEADER = "X-Retriva-User"

router = APIRouter(prefix="/api/v2/change-sets", tags=["change-sets"])

_STATUS = {
    ChangeSetNotFound: 404,
    ChangeSetNotOpen: 409,
    ChangeSetExpired: 409,
    PreviewHashMismatch: 409,
    TargetConfirmationRequired: 409,
    TooManyItems: 409,
    UnknownItems: 422,
}


def _enabled() -> None:
    from retriva.config import settings
    if not settings.change_sets_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


def _principal(request: Request) -> str:
    value = (request.headers.get(PRINCIPAL_HEADER) or "").strip()
    if not value or len(value) > 256:
        raise HTTPException(status_code=401, detail={
            "code": "principal_required",
            "message": "an authenticated principal is required"})
    return value


def _tenant(request: Request) -> str:
    from retriva.ingestion_api.durable_jobs import resolve_request_tenant
    return resolve_request_tenant(request)


def _error(exc: ChangeSetError) -> JSONResponse:
    body: Dict[str, Any] = {"code": exc.code, "message": str(exc)}
    if isinstance(exc, TargetConfirmationRequired):
        body["item_ids"] = exc.item_ids
    if isinstance(exc, UnknownItems):
        body["item_ids"] = list(exc.args[0]) if exc.args else []
        body["message"] = "unknown or already resolved items"
    return JSONResponse(status_code=_STATUS.get(type(exc), 409),
                        content={"detail": body})


def _item_view(item, viewer: str, can) -> Dict[str, Any]:
    return {
        "item_id": item.item_id, "position": item.position,
        "operation_id": item.operation_id, "title": item.title,
        "preview": item.preview, "target_label": item.target_label,
        "warnings": list(item.warnings),
        "required_permission": item.permission,
        "can_commit": bool(can(viewer, item.permission)),
        "destructive": item.destructive,
        "reversibility": item.reversibility,
        "needs_target_confirmation": item.needs_target_confirmation,
        "proposed_by": item.proposer_id,
        "result": item.result.value, "result_detail": item.result_detail,
        "committed_by": item.committed_by,
        "resolved_at": (item.resolved_at.isoformat()
                        if item.resolved_at else None),
    }


def _set_view(cs: ChangeSet, viewer: str, can) -> Dict[str, Any]:
    return {
        "change_set_id": cs.change_set_id, "session_id": cs.session_id,
        "status": cs.status.value, "preview_hash": preview_hash(cs.items),
        "created_at": cs.created_at.isoformat(),
        "expires_at": cs.expires_at.isoformat(),
        "proposed_by": cs.created_by, "committed_by": cs.committed_by,
        "committed_at": (cs.committed_at.isoformat()
                         if cs.committed_at else None),
        "items": [_item_view(i, viewer, can) for i in cs.items],
    }


def _summary(cs: ChangeSet) -> Dict[str, Any]:
    return {
        "change_set_id": cs.change_set_id, "status": cs.status.value,
        "proposed_by": cs.created_by, "committed_by": cs.committed_by,
        "created_at": cs.created_at.isoformat(),
        "committed_at": (cs.committed_at.isoformat()
                         if cs.committed_at else None),
        "item_count": len(cs.items),
    }


class ProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(min_length=1, max_length=128)
    operation_id: str = Field(min_length=3, max_length=97)
    args: Dict[str, Any] = Field(default_factory=dict)


class CommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    item_ids: Optional[List[str]] = Field(default=None, max_length=50)
    destructive_confirmation: List[str] = Field(default_factory=list,
                                                max_length=50)


@router.get("/operations")
def list_operations() -> List[Dict[str, Any]]:
    """The declared operations, for the gateway's propose tools."""
    _enabled()
    service = get_change_set_service()
    return [d.to_public() for d in service.declarations()]


@router.post("/proposals", status_code=201)
def propose(body: ProposalRequest, request: Request):
    _enabled()
    principal, tenant = _principal(request), _tenant(request)
    service = get_change_set_service()
    try:
        outcome = service.propose(
            tenant_id=tenant, session_id=body.session_id,
            principal_id=principal, operation_id=body.operation_id,
            args=body.args)
    except KeyError:
        return JSONResponse(status_code=404, content={"detail": {
            "code": "unknown_operation",
            "message": "no such operation"}})
    except TargetAmbiguous as exc:
        return JSONResponse(status_code=409, content={"detail": {
            "code": "target_ambiguous", "message": str(exc),
            "candidates": list(exc.candidates)[:20]}})
    except PreparationInvalid as exc:
        return JSONResponse(status_code=422, content={"detail": {
            "code": "change_invalid", "message": str(exc)}})
    except ChangeSetError as exc:
        return _error(exc)
    return {"item_id": outcome.item.item_id,
            "change_set": _set_view(outcome.change_set, principal,
                                    service.can)}


@router.get("/current")
def current(request: Request,
            session_id: str = Query(min_length=1, max_length=128)):
    _enabled()
    principal, tenant = _principal(request), _tenant(request)
    service = get_change_set_service()
    cs = service.current(tenant, session_id)
    if cs is None:
        return JSONResponse(status_code=404, content={"detail": {
            "code": "no_open_change_set",
            "message": "no open change set for this session"}})
    return _set_view(cs, principal, service.can)


@router.get("")
def list_change_sets(request: Request,
                     limit: int = Query(default=50, ge=1, le=200),
                     session_id: Optional[str] = Query(
                         default=None, min_length=1, max_length=128)):
    _enabled()
    _principal(request)
    service = get_change_set_service()
    return [_summary(cs) for cs in service.list_sets(_tenant(request),
                                                     limit, session_id)]


@router.get("/{change_set_id}")
def get_change_set(change_set_id: str, request: Request):
    _enabled()
    principal, tenant = _principal(request), _tenant(request)
    service = get_change_set_service()
    try:
        return _set_view(service.get(tenant, change_set_id), principal,
                         service.can)
    except ChangeSetError as exc:
        return _error(exc)


@router.delete("/{change_set_id}/items/{item_id}", status_code=204)
def remove_item(change_set_id: str, item_id: str, request: Request):
    _enabled()
    _principal(request)
    service = get_change_set_service()
    try:
        service.remove_item(_tenant(request), change_set_id, item_id)
    except ChangeSetError as exc:
        return _error(exc)
    return Response(status_code=204)


@router.post("/{change_set_id}/discard")
def discard(change_set_id: str, request: Request):
    _enabled()
    principal, tenant = _principal(request), _tenant(request)
    service = get_change_set_service()
    try:
        return _set_view(service.discard(tenant, change_set_id), principal,
                         service.can)
    except ChangeSetError as exc:
        return _error(exc)


@router.post("/{change_set_id}/commit")
def commit(change_set_id: str, body: CommitRequest, request: Request):
    _enabled()
    principal, tenant = _principal(request), _tenant(request)
    service = get_change_set_service()
    try:
        cs = service.commit(
            tenant_id=tenant, change_set_id=change_set_id,
            committer_id=principal, preview_hash_seen=body.preview_hash,
            item_ids=body.item_ids,
            target_confirmations=body.destructive_confirmation)
    except ChangeSetError as exc:
        return _error(exc)
    return _set_view(cs, principal, service.can)
