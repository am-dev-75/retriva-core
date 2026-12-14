# SPDX-License-Identifier: Apache-2.0
"""Core conversation-store routes (Spec 042 §5, §8; ADR-046).

Called by the Gateway only, which is the product session and security
boundary: it resolves the trusted principal and sends it in
``X-Retriva-User``; the tenant comes from the Core tenant resolver.  The
public contract is the Gateway's ``/api/v2/conversations``; these routes
are the store primitives behind it.  With ``chat_history_enabled`` off
every route answers 404 as if it did not exist.
"""

from __future__ import annotations

import base64
import json
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from retriva.chat_history import domain as d

PRINCIPAL_HEADER = "X-Retriva-User"

router = APIRouter(prefix="/api/v2/chat-store", tags=["chat-store"])

_lock = threading.Lock()
_store = None


def get_chat_store():
    global _store
    with _lock:
        if _store is None:
            from retriva.chat_history.postgres import PostgresChatStore
            from retriva.infrastructure.postgres.config import (
                get_platform_settings)
            _store = PostgresChatStore(get_platform_settings())
        return _store


def set_chat_store(store) -> None:
    """Test seam."""
    global _store
    with _lock:
        _store = store


def _settings():
    from retriva.config import settings
    return settings


def _enabled() -> None:
    if not _settings().chat_history_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


def _principal(request: Request) -> str:
    value = (request.headers.get(PRINCIPAL_HEADER) or "").strip()
    if not value or len(value) > 256:
        raise HTTPException(status_code=401, detail={
            "code": "CHAT_AUTH_REQUIRED",
            "message": "an authenticated principal is required"})
    return value


def _tenant(request: Request) -> str:
    from retriva.ingestion_api.durable_jobs import resolve_request_tenant
    return resolve_request_tenant(request)


def _ctx(request: Request):
    _enabled()
    return get_chat_store(), _tenant(request), _principal(request)


def _error(exc: d.ChatError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"detail": {
        "code": exc.code, "message": str(exc)[:512], **{
            k: v for k, v in exc.detail.items()
            if isinstance(v, (str, int, bool))}}})


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def conversation_out(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "conversation_id": row["conversation_id"],
        "title": row.get("title"),
        "title_source": row.get("title_source", "none"),
        "lifecycle_state": row["lifecycle_state"],
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
        "last_user_activity_at": _iso(row.get("last_user_activity_at")),
        "expires_at": _iso(row.get("expires_at")),
        "purge_after": _iso(row.get("purge_after")),
        "summary_version": row.get("summary_version", 0),
        "message_count": row.get("message_count", 0),
        "row_version": row.get("row_version", 1),
    }


def message_out(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "message_id": row["message_id"],
        "sequence_number": row["sequence_number"],
        "role": row["role"],
        "content": row.get("content"),
        "status": row["status"],
        "error_code": row.get("error_code"),
        "created_at": _iso(row.get("created_at")),
        "completed_at": _iso(row.get("completed_at")),
        "kb_ids_snapshot": list(row.get("kb_ids_snapshot") or []),
        "metadata_filter_mode_snapshot":
            row.get("metadata_filter_mode_snapshot"),
        "completion_of_message_id": row.get("completion_of_message_id"),
        "turn_context": row.get("turn_context") or {},
        "tool_summaries": list((row.get("structured_payload") or {})
                               .get("tool_summaries", [])),
    }


def _cursor_out(row: Dict[str, Any]) -> str:
    raw = json.dumps([row["last_user_activity_at"].isoformat(),
                      row["conversation_id"]])
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _cursor_in(cursor: Optional[str]):
    if not cursor:
        return None
    try:
        pad = "=" * (-len(cursor) % 4)
        ts, cid = json.loads(base64.urlsafe_b64decode(cursor + pad))
        return datetime.fromisoformat(ts), str(cid)
    except Exception:  # noqa: BLE001
        raise d.ValidationFailed("invalid cursor")


class CreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Optional[str] = Field(default=None, max_length=200)
    default_kb_context: Dict[str, Any] = Field(default_factory=dict)


class PatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Optional[str] = Field(default=None, max_length=200)
    title_set: bool = False
    lifecycle_state: Optional[str] = None
    expected_row_version: Optional[int] = Field(default=None, ge=1)


class UserMessageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1)
    idempotency_key: Optional[str] = None
    kb_ids: List[str] = Field(default_factory=list, max_length=50)
    metadata_filters: List[Dict[str, Any]] = Field(default_factory=list,
                                                   max_length=50)
    metadata_filter_mode: Optional[str] = None
    correlation_id: Optional[str] = Field(default=None, max_length=128)


class CompletionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_message_id: str = Field(pattern=r"^msg_[0-9a-f]{32}$")


class RefBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resource_type: str
    resource_id: str = Field(min_length=1, max_length=128)
    tool_name: Optional[str] = None
    call_id: Optional[str] = Field(default=None, max_length=128)
    safe_summary: Dict[str, Any] = Field(default_factory=dict)


class FinalizeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1)
    tool_summaries: List[Dict[str, Any]] = Field(default_factory=list,
                                                 max_length=40)
    turn_context: Dict[str, Any] = Field(default_factory=dict)
    refs: List[RefBody] = Field(default_factory=list, max_length=160)
    model_provider: Optional[str] = Field(default=None, max_length=64)
    model_id: Optional[str] = Field(default=None, max_length=128)
    prompt_version: Optional[str] = Field(default=None, max_length=64)
    token_count: Optional[int] = Field(default=None, ge=0)


class FailBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    error_code: str
    cancelled: bool = False
    # Spec 059 R-1: the categorical record of the interrupted turn.
    turn_context: Dict[str, Any] = Field(default_factory=dict)


class ExportRecordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: str = Field(pattern=r"^(json|markdown)$")
    message_count: int = Field(ge=0)


@router.get("/retention-policy")
def retention_policy():
    _enabled()
    return {"default_days": _settings().chat_history_retention_days,
            "min_days": d.MIN_RETENTION_DAYS,
            "max_days": d.MAX_RETENTION_DAYS,
            "purge_grace_days": d.PURGE_GRACE_DAYS,
            "export_enabled": True, "sharing_enabled": False,
            "legal_hold_enabled": False}


@router.post("/conversations", status_code=201)
def create(request: Request, body: CreateBody = CreateBody()):
    store, tenant, owner = _ctx(request)
    try:
        row = store.create_conversation(
            tenant, owner,
            retention_days=_settings().chat_history_retention_days,
            default_kb_context=body.default_kb_context, title=body.title)
    except d.ChatError as exc:
        return _error(exc)
    return conversation_out(row)


@router.get("/conversations")
def list_conversations(request: Request,
                       state: str = Query("active",
                                          pattern=r"^(active|archived|expired)$"),
                       limit: int = Query(20, ge=1, le=100),
                       cursor: Optional[str] = Query(None, max_length=512)):
    store, tenant, owner = _ctx(request)
    try:
        rows = store.list_conversations(tenant, owner, states=(state,),
                                        limit=limit,
                                        before=_cursor_in(cursor))
    except d.ChatError as exc:
        return _error(exc)
    more = len(rows) > limit
    rows = rows[:limit]
    return {"items": [conversation_out(r) for r in rows],
            "next_cursor": _cursor_out(rows[-1]) if more and rows else None}


@router.get("/conversations/{conversation_id}")
def get_one(conversation_id: str, request: Request):
    store, tenant, owner = _ctx(request)
    try:
        return conversation_out(store.get_conversation(tenant, owner,
                                                       conversation_id))
    except d.ChatError as exc:
        return _error(exc)


@router.patch("/conversations/{conversation_id}")
def patch(conversation_id: str, body: PatchBody, request: Request):
    store, tenant, owner = _ctx(request)
    try:
        kwargs: Dict[str, Any] = {
            "expected_row_version": body.expected_row_version,
            "lifecycle_state": body.lifecycle_state}
        if body.title_set:
            kwargs["title"] = body.title
        return conversation_out(store.update_conversation(
            tenant, owner, conversation_id, **kwargs))
    except d.ChatError as exc:
        return _error(exc)


@router.delete("/conversations/{conversation_id}", status_code=202)
def delete(conversation_id: str, request: Request):
    store, tenant, owner = _ctx(request)
    try:
        out = store.soft_delete(tenant, owner, conversation_id)
    except d.ChatError as exc:
        return _error(exc)
    return {"conversation_id": conversation_id,
            "lifecycle_state": "deleted",
            "purge_after": _iso(out.get("purge_after"))}


@router.get("/conversations/{conversation_id}/messages")
def messages(conversation_id: str, request: Request,
             after_sequence: int = Query(0, ge=0),
             limit: int = Query(50, ge=1, le=200)):
    store, tenant, owner = _ctx(request)
    try:
        rows = store.list_messages(tenant, owner, conversation_id,
                                   after_sequence=after_sequence,
                                   limit=limit)
    except d.ChatError as exc:
        return _error(exc)
    more = len(rows) > limit
    rows = rows[:limit]
    return {"items": [message_out(r) for r in rows],
            "next_after_sequence": (rows[-1]["sequence_number"]
                                    if more and rows else None)}


@router.post("/conversations/{conversation_id}/user-messages")
def append_user(conversation_id: str, body: UserMessageBody,
                request: Request):
    store, tenant, owner = _ctx(request)
    try:
        row, replayed = store.append_user_message(
            tenant, owner, conversation_id, body.content,
            idempotency_key=body.idempotency_key, kb_ids=body.kb_ids,
            metadata_filters=body.metadata_filters,
            metadata_filter_mode=body.metadata_filter_mode,
            correlation_id=body.correlation_id)
    except d.ChatError as exc:
        return _error(exc)
    return JSONResponse(status_code=200 if replayed else 201, content={
        "message": message_out(row), "replayed": replayed})


@router.post("/conversations/{conversation_id}/completions")
def pending(conversation_id: str, body: CompletionBody, request: Request):
    store, tenant, owner = _ctx(request)
    try:
        row, outcome = store.create_pending_assistant(
            tenant, owner, conversation_id, body.user_message_id)
    except d.ChatError as exc:
        return _error(exc)
    return {"message": message_out(row), "outcome": outcome}


@router.post("/conversations/{conversation_id}/completions/"
             "{message_id}/finalize")
def finalize(conversation_id: str, message_id: str, body: FinalizeBody,
             request: Request):
    store, tenant, owner = _ctx(request)
    try:
        row = store.finalize_assistant(
            tenant, owner, conversation_id, message_id, body.content,
            structured_payload=({"tool_summaries": body.tool_summaries}
                                if body.tool_summaries else None),
            turn_context=body.turn_context,
            refs=[d.ResourceRef(**r.model_dump()) for r in body.refs],
            model_provider=body.model_provider, model_id=body.model_id,
            prompt_version=body.prompt_version,
            token_count=body.token_count)
    except d.ChatError as exc:
        return _error(exc)
    return {"message": message_out(row)}


@router.post("/conversations/{conversation_id}/completions/"
             "{message_id}/fail")
def fail(conversation_id: str, message_id: str, body: FailBody,
         request: Request):
    store, tenant, owner = _ctx(request)
    try:
        done = store.fail_assistant(tenant, owner, conversation_id,
                                    message_id, body.error_code,
                                    cancelled=body.cancelled,
                                    turn_context=body.turn_context or None)
    except d.ChatError as exc:
        return _error(exc)
    return {"failed": done}


@router.get("/conversations/{conversation_id}/history-context")
def history(conversation_id: str, request: Request,
            before_sequence: Optional[int] = Query(None, ge=1),
            max_messages: int = Query(12, ge=0, le=12)):
    store, tenant, owner = _ctx(request)
    try:
        ctx = store.history_context(tenant, owner, conversation_id,
                                    before_sequence=before_sequence,
                                    max_messages=max_messages)
    except d.ChatError as exc:
        return _error(exc)
    return ctx.as_dict()


@router.post("/conversations/{conversation_id}/reset-context")
def reset(conversation_id: str, request: Request):
    store, tenant, owner = _ctx(request)
    try:
        return store.reset_context(tenant, owner, conversation_id)
    except d.ChatError as exc:
        return _error(exc)


@router.post("/conversations/{conversation_id}/export-record")
def export_record(conversation_id: str, body: ExportRecordBody,
                  request: Request):
    store, tenant, owner = _ctx(request)
    try:
        store.record_export(tenant, owner, conversation_id, body.format,
                            body.message_count)
    except d.ChatError as exc:
        return _error(exc)
    return {"recorded": True}
