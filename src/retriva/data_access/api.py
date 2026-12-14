# SPDX-License-Identifier: Apache-2.0
"""Core data-view routes (Spec 053 §6; internal, called by the gateway).

The acting principal comes from the gateway-injected ``X-Retriva-User``
header and the tenant from the Core tenant resolver, as for change sets
(Spec 052).  The session id travels in the body, as for change-set
proposals.  With ``DATA_QUERY_ENABLED`` off every route answers 404 as
if it did not exist.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from retriva.data_access.errors import DataAccessError
from retriva.data_access.service import get_query_service

PRINCIPAL_HEADER = "X-Retriva-User"
CORRELATION_HEADER = "X-Correlation-ID"

router = APIRouter(prefix="/api/v2/data", tags=["data"])


def _enabled() -> None:
    from retriva.config import settings
    if not settings.data_query_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


def _principal(request: Request) -> str:
    value = (request.headers.get(PRINCIPAL_HEADER) or "").strip()
    if not value:
        raise HTTPException(status_code=401, detail={
            "code": "principal_required",
            "message": "an authenticated principal is required"})
    return value[:256]


def _tenant(request: Request) -> str:
    from retriva.ingestion_api.durable_jobs import resolve_request_tenant
    return resolve_request_tenant(request)


def _error(err: DataAccessError) -> JSONResponse:
    return JSONResponse(status_code=err.http_status, content=err.to_dict())


class QueryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=20000)
    purpose: Optional[str] = Field(default=None, max_length=200)
    save_as: Optional[str] = Field(default=None, max_length=84)
    session_id: Optional[str] = Field(default=None, min_length=1,
                                      max_length=128)


@router.get("/status")
def data_status(request: Request):
    _enabled()
    _principal(request)
    return get_query_service().status()


def _writes_enabled() -> bool:
    from retriva.config import settings
    return bool(settings.data_write_enabled)


#: Spec 061 R-1: the permission of the full-read views.
READ_ALL_PERMISSION = "data:READ_ALL"


@router.get("/capabilities")
def capabilities(request: Request):
    """Spec 061 R-5: what the caller may do with data, as booleans only
    (the Gateway's admission of a full-rights principal)."""
    _enabled()
    principal = _principal(request)
    from retriva.config import settings
    from retriva.data_access.write_service import WRITE_PERMISSION
    can = get_query_service().has_permission
    return {"read_all": bool(can(principal, READ_ALL_PERMISSION)),
            "write": bool(_writes_enabled()
                          and can(principal, WRITE_PERMISSION)),
            "change_sets": bool(settings.change_sets_enabled)}


@router.get("/views")
def list_views(request: Request):
    _enabled()
    principal = _principal(request)
    try:
        out = get_query_service().list_views(principal)
        if _writes_enabled():
            # Spec 056 §7: the writable tables, so the model writes
            # valid statements (details through /views/{table}).
            from retriva.data_access.write_service import get_write_service
            out["writable_tables"] = [
                {k: t[k] for k in ("name", "description", "statements")}
                for t in get_write_service().list_tables(principal)]
        return out
    except DataAccessError as err:
        return _error(err)


@router.get("/views/{name}")
def describe_view(name: str, request: Request):
    _enabled()
    principal = _principal(request)
    try:
        if _writes_enabled():
            from retriva.data_access.write_service import get_write_service
            for table in get_write_service().list_tables(principal):
                if table["name"] == name:
                    # Spec 061 R-2: a full-read view of the same name
                    # describes every readable column; the write
                    # declaration says what may be written.
                    try:
                        view = get_query_service().describe_view(
                            principal, name)
                    except DataAccessError:
                        return dict(table, writable=True)
                    return dict(table, writable=True, readable={
                        k: view[k] for k in ("description", "columns",
                                             "keys", "examples")
                        if k in view})
        return get_query_service().describe_view(principal, name)
    except DataAccessError as err:
        return _error(err)


@router.post("/query")
def run_query(body: QueryBody, request: Request):
    _enabled()
    principal = _principal(request)
    tenant = _tenant(request)
    try:
        return get_query_service().run(
            sql=body.sql, tenant_id=tenant, principal=principal,
            session_id=body.session_id,
            correlation_id=request.headers.get(CORRELATION_HEADER),
            purpose=body.purpose, save_as=body.save_as)
    except DataAccessError as err:
        return _error(err)
