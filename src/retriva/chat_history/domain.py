# SPDX-License-Identifier: Apache-2.0
"""Domain of the persistent conversation store (Spec 042 §6, §8, §18, §19).

Typed errors carry the public error codes of §19; the Gateway maps them
to HTTP statuses.  Limits are the §18 limits; the reference vocabulary is
the closed list of Revision 2 R2-4.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

HISTORY_POLICY_VERSION = "042.r2.v1"

MAX_MESSAGE_BYTES = 32 * 1024
MAX_TITLE_CHARS = 200
MAX_PAYLOAD_BYTES = 16 * 1024
MAX_SAFE_SUMMARY_BYTES = 4 * 1024
MAX_SNAPSHOT_BYTES = 4 * 1024
MAX_TURN_CONTEXT_BYTES = 4 * 1024
MAX_REFS_PER_TURN = 20

DEFAULT_RETENTION_DAYS = 90
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 365
PURGE_GRACE_DAYS = 30
COMPLETION_LEASE_SECONDS = 120

LIFECYCLE_STATES = ("active", "archived", "expired", "deleted")
VISIBLE_STATES = ("active", "archived")

#: Revision 2 R2-4: closed per release.
RESOURCE_TYPES: Tuple[str, ...] = (
    "organization", "import_batch", "import_row", "campaign",
    "campaign_history_batch", "change_set", "change_set_item",
    "acp_version", "cohort_version", "enrichment_job", "attachment",
    "artifact", "query", "workspace_run", "job")

#: §12 / R2-4: the only keys a stored tool summary may carry.
TOOL_SUMMARY_KEYS = ("tool_name", "call_id", "status", "error_code",
                     "count", "refs", "views", "row_count", "truncated",
                     "digest")

_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")
_ERROR_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]{0,95}$")


class ChatError(Exception):
    """A typed conversation-store error (§19)."""

    code = "CHAT_INTERNAL_ERROR"
    status = 500

    def __init__(self, message: str = "", **detail: Any) -> None:
        super().__init__(message or self.code)
        self.detail = detail


class ConversationNotFound(ChatError):
    """Unknown, another principal's, or another tenant's (opaque)."""
    code, status = "CHAT_CONVERSATION_NOT_FOUND", 404


class ConversationInvalid(ChatError):
    """Expired or deleted."""
    code, status = "CHAT_CONVERSATION_INVALID", 410


class StateConflict(ChatError):
    code, status = "CHAT_STATE_CONFLICT", 409


class IdempotencyConflict(ChatError):
    code, status = "CHAT_IDEMPOTENCY_CONFLICT", 409


class MessageTooLarge(ChatError):
    code, status = "CHAT_MESSAGE_TOO_LARGE", 413


class ValidationFailed(ChatError):
    code, status = "CHAT_VALIDATION_ERROR", 422


class RetentionPolicyViolation(ChatError):
    code, status = "CHAT_RETENTION_POLICY_VIOLATION", 422


class StoreUnavailable(ChatError):
    code, status = "CHAT_STORE_UNAVAILABLE", 503


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)


def _bytes(value: Any) -> int:
    return len(canonical_json(value).encode("utf-8"))


def check_content(content: str) -> str:
    if not isinstance(content, str) or not content.strip():
        raise ValidationFailed("message content is required")
    if len(content.encode("utf-8")) > MAX_MESSAGE_BYTES:
        raise MessageTooLarge("message exceeds 32 KiB",
                              limit_bytes=MAX_MESSAGE_BYTES)
    return content


def check_idempotency_key(key: Optional[str]) -> Optional[str]:
    if key is None:
        return None
    if not _IDEMPOTENCY_KEY.match(key):
        raise ValidationFailed("idempotency key must be 8-128 characters "
                               "of [A-Za-z0-9_.:-]")
    return key


def check_title(title: Optional[str]) -> Optional[str]:
    if title is None:
        return None
    title = " ".join(title.split())
    if not title:
        return None
    if len(title) > MAX_TITLE_CHARS:
        raise ValidationFailed("title exceeds 200 characters")
    return title


def check_retention_days(days: int) -> int:
    if not isinstance(days, int) or not (
            MIN_RETENTION_DAYS <= days <= MAX_RETENTION_DAYS):
        raise RetentionPolicyViolation(
            "retention must be between 1 and 365 days")
    return days


def check_error_code(code: str) -> str:
    if not _ERROR_CODE.match(code or ""):
        raise ValidationFailed("error code must be UPPER_SNAKE")
    return code


def check_bounded(value: Any, limit: int, what: str) -> Any:
    if _bytes(value) > limit:
        raise ValidationFailed(f"{what} exceeds {limit} bytes")
    return value


def fingerprint(conversation_id: str, idempotency_key: Optional[str],
                content_sha: str) -> str:
    """Server-computed idempotency fingerprint (§8 step 2)."""
    return sha256_text(canonical_json(
        [conversation_id, idempotency_key or "", content_sha]))


@dataclass(frozen=True)
class ResourceRef:
    """One typed reference of a turn (R2-4)."""
    resource_type: str
    resource_id: str
    tool_name: Optional[str] = None
    call_id: Optional[str] = None
    safe_summary: Dict[str, Any] = field(default_factory=dict)

    def validated(self) -> "ResourceRef":
        if self.resource_type not in RESOURCE_TYPES:
            raise ValidationFailed("unknown reference type",
                                   resource_type=self.resource_type)
        if not (1 <= len(self.resource_id or "") <= 128):
            raise ValidationFailed("reference id must be 1-128 characters")
        if self.tool_name is not None and not _TOOL_NAME.match(
                self.tool_name):
            raise ValidationFailed("invalid tool name")
        check_bounded(self.safe_summary, MAX_SAFE_SUMMARY_BYTES,
                      "safe_summary")
        return self


def minimized_tool_summary(summary: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only the allow-listed keys of a stored tool summary (§12,
    R2-4, R2-5); never rows, code output or file content."""
    out = {k: summary[k] for k in TOOL_SUMMARY_KEYS if k in summary}
    refs = out.get("refs")
    if refs is not None:
        if not isinstance(refs, list) or len(refs) > MAX_REFS_PER_TURN:
            raise ValidationFailed("at most 20 references per tool call")
        clean = []
        for ref in refs:
            if (not isinstance(ref, dict)
                    or ref.get("type") not in RESOURCE_TYPES
                    or not isinstance(ref.get("id"), str)
                    or not 1 <= len(ref["id"]) <= 128):
                raise ValidationFailed("invalid reference")
            clean.append({"type": ref["type"], "id": ref["id"]})
        out["refs"] = clean
    if "digest" in out:
        digest = str(out["digest"])
        out["digest"] = digest[:300]
    return check_bounded(out, MAX_SAFE_SUMMARY_BYTES, "tool summary")


def derive_title(first_message: str) -> Optional[str]:
    """Deterministic local title from the first user turn (§19, D-14):
    first line, whitespace collapsed, long digit runs and e-mail-like
    tokens redacted, at most 60 characters on a word boundary."""
    line = next((ln for ln in first_message.splitlines() if ln.strip()), "")
    line = re.sub(r"\S+@\S+", "…", line)
    line = re.sub(r"\d{6,}", "…", line)
    line = re.sub(r"(?i)\b(password|token|secret|api[_-]?key)\b\S*", "…",
                  line)
    line = " ".join(line.split())
    if not line:
        return None
    if len(line) <= 60:
        return line
    cut = line[:60].rsplit(" ", 1)[0] or line[:60]
    return cut.rstrip(",.;:") + "…"


@dataclass(frozen=True)
class HistoryTurn:
    message_id: str
    sequence_number: int
    role: str  # user | assistant
    content: str
    tool_summaries: Tuple[Dict[str, Any], ...] = ()
    turn_context: Dict[str, Any] = field(default_factory=dict)
    kb_ids_snapshot: Tuple[str, ...] = ()


@dataclass(frozen=True)
class ConversationHistoryContext:
    """The validated, server-originated history DTO (§10).  Built only by
    the Core store from complete turns of one owned conversation."""
    conversation_id: str
    tenant_id: str
    owner_principal_id: str
    policy_version: str
    turns: Tuple[HistoryTurn, ...]
    included_message_ids: Tuple[str, ...]
    dropped_sequence_ranges: Tuple[Tuple[int, int], ...]
    reset_after_sequence: int
    summary_version: int
    summary_text: Optional[str]
    refs: Tuple[Dict[str, str], ...]
    lineage_id: str
    #: Spec 059 R-1/R-4: the latest exchange, when its answer was
    #: interrupted (failed, cancelled, or complete with an
    #: ``interrupted`` record): status, error code, categorical turn
    #: context and the original request it worked on.
    interrupted: Optional[Dict[str, Any]] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "conversation_id": self.conversation_id,
            "policy_version": self.policy_version,
            "turns": [{
                "message_id": t.message_id,
                "sequence_number": t.sequence_number,
                "role": t.role, "content": t.content,
                "tool_summaries": list(t.tool_summaries),
                "turn_context": t.turn_context,
                "kb_ids_snapshot": list(t.kb_ids_snapshot),
            } for t in self.turns],
            "included_message_ids": list(self.included_message_ids),
            "dropped_sequence_ranges": [list(r) for r in
                                        self.dropped_sequence_ranges],
            "reset_after_sequence": self.reset_after_sequence,
            "summary_version": self.summary_version,
            "summary_text": self.summary_text,
            "refs": list(self.refs),
            "lineage_id": self.lineage_id,
            "interrupted": self.interrupted,
        }


def history_lineage_id(conversation_id: str, message_ids: List[str],
                       policy_version: str) -> str:
    return "lin_" + sha256_text(canonical_json(
        [conversation_id, policy_version, message_ids]))[:32]
