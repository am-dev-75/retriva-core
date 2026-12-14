# SPDX-License-Identifier: Apache-2.0
"""PostgreSQL conversation store (Spec 042 §7, §8, §16; ADR-046).

Each primitive opens one connection as the Core runtime role, sets the
tenant with ``SET LOCAL`` and runs one transaction; no transaction spans
a provider call (§8).  Ownership (tenant + trusted principal) is checked
in every statement on top of forced RLS; an unknown or foreign
conversation is an opaque :class:`ConversationNotFound`.

The cross-tenant lease sweep and the purge run on the migrator
connection with the GUC ``app.chat_privileged_purge``.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import psycopg2
from psycopg2.extras import Json, RealDictCursor

from retriva.chat_history import domain as d
from retriva.infrastructure.postgres.tenant import set_tenant_context

_PRIVILEGED_GUC = "app.chat_privileged_purge"

_CONVERSATION_COLUMNS = (
    "conversation_id, owner_principal_id, title, title_source, "
    "lifecycle_state, history_policy_version, summary_version, "
    "default_kb_context, retention_days, message_count, created_at, updated_at, "
    "last_user_activity_at, expires_at, purge_after, deleted_at, "
    "row_version")

_MESSAGE_COLUMNS = (
    "message_id, conversation_id, sequence_number, role, content, "
    "content_sha256, structured_payload, status, error_code, actor_type, "
    "actor_id, model_provider, model_id, prompt_version, kb_ids_snapshot, "
    "metadata_filters_snapshot, metadata_filter_mode_snapshot, "
    "turn_context, token_count, character_count, redaction_state, "
    "completion_of_message_id, client_idempotency_key, created_at, "
    "completed_at")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class PostgresChatStore:
    """The conversation authority's repository primitives."""

    def __init__(self, settings, *, clock=_now) -> None:
        self._settings = settings
        self._clock = clock

    # -- plumbing ----------------------------------------------------------

    @contextmanager
    def _tx(self, tenant_id: Optional[str] = None, *,
            privileged: bool = False) -> Iterator[Any]:
        try:
            conn = psycopg2.connect(**self._settings.connection_kwargs(
                "migrator" if privileged else "core"))
        except psycopg2.OperationalError as exc:
            raise d.StoreUnavailable(exc.__class__.__name__) from exc
        try:
            with conn:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    if tenant_id is not None:
                        set_tenant_context(cur, tenant_id)
                    if privileged:
                        cur.execute("SELECT set_config(%s, 'granted', true)",
                                    (_PRIVILEGED_GUC,))
                    yield cur
        finally:
            conn.close()

    @staticmethod
    def _event(cur, tenant_id: str, conversation_id: Optional[str],
               action: str, actor_type: str, actor_id: Optional[str],
               reason_code: str, metadata: Optional[Dict] = None) -> None:
        cur.execute(
            "INSERT INTO chat.retention_events (tenant_id, "
            "retention_event_id, conversation_id, action, actor_type, "
            "actor_id, reason_code, metadata) VALUES "
            "(%s, %s, %s, %s, %s, %s, %s, %s)",
            (tenant_id, d.new_id("rev"), conversation_id, action,
             actor_type, actor_id, reason_code, Json(metadata or {})))

    def _owned(self, cur, owner: str, conversation_id: str, *,
               lock: bool = False, allow: Sequence[str] = d.VISIBLE_STATES
               ) -> Dict[str, Any]:
        cur.execute(
            f"SELECT {_CONVERSATION_COLUMNS} FROM chat.conversations "
            "WHERE conversation_id = %s AND owner_principal_id = %s"
            + (" FOR UPDATE" if lock else ""),
            (conversation_id, owner))
        row = cur.fetchone()
        if row is None:
            raise d.ConversationNotFound()
        state = row["lifecycle_state"]
        if state in ("active", "archived") and row["expires_at"] <= \
                self._clock():
            state = "expired"
        if state not in allow:
            if state in ("expired", "deleted"):
                raise d.ConversationInvalid(state=state)
            raise d.StateConflict(state=state)
        row["lifecycle_state"] = state
        return dict(row)

    # -- conversations -----------------------------------------------------

    def create_conversation(self, tenant_id: str, owner: str, *,
                            retention_days: int = d.DEFAULT_RETENTION_DAYS,
                            default_kb_context: Optional[Dict] = None,
                            title: Optional[str] = None) -> Dict[str, Any]:
        d.check_retention_days(retention_days)
        title = d.check_title(title)
        context = d.check_bounded(default_kb_context or {},
                                  d.MAX_SNAPSHOT_BYTES,
                                  "default_kb_context")
        now = self._clock()
        conversation_id = d.new_id("conv")
        with self._tx(tenant_id) as cur:
            cur.execute(
                "INSERT INTO chat.conversations (tenant_id, conversation_id, "
                "owner_principal_id, title, title_source, "
                "history_policy_version, default_kb_context, retention_days, "
                "created_at, updated_at, last_user_activity_at, expires_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                f"RETURNING {_CONVERSATION_COLUMNS}",
                (tenant_id, conversation_id, owner, title,
                 "manual" if title else "none", d.HISTORY_POLICY_VERSION,
                 Json(context), retention_days, now, now, now,
                 now + timedelta(days=retention_days)))
            row = dict(cur.fetchone())
            self._event(cur, tenant_id, conversation_id, "create", "user",
                        owner, "USER_REQUEST")
            return row

    def get_conversation(self, tenant_id: str, owner: str,
                         conversation_id: str) -> Dict[str, Any]:
        with self._tx(tenant_id) as cur:
            return self._owned(cur, owner, conversation_id,
                               allow=("active", "archived", "expired"))

    def list_conversations(self, tenant_id: str, owner: str, *,
                           states: Sequence[str] = ("active",),
                           limit: int = 30,
                           before: Optional[Tuple[datetime, str]] = None
                           ) -> List[Dict[str, Any]]:
        """Most recent user activity first; keyset cursor ``before``.
        Deleted conversations are never listed (§16)."""
        wanted = [s for s in states if s in ("active", "archived",
                                             "expired")]
        if not wanted:
            raise d.ValidationFailed("unknown lifecycle filter")
        now = self._clock()
        clauses, params = [], [owner]
        stored = [s for s in wanted if s != "expired"]
        state_sql = []
        if stored:
            state_sql.append("(lifecycle_state = ANY(%s) AND expires_at > %s)")
            params += [stored, now]
        if "expired" in wanted:
            state_sql.append("(lifecycle_state = 'expired' OR "
                             "(lifecycle_state IN ('active','archived') "
                             "AND expires_at <= %s))")
            params.append(now)
        clauses.append("(" + " OR ".join(state_sql) + ")")
        if before is not None:
            clauses.append("(last_user_activity_at, conversation_id) < "
                           "(%s, %s)")
            params += [before[0], before[1]]
        params.append(max(1, min(int(limit), 100)) + 1)
        with self._tx(tenant_id) as cur:
            cur.execute(
                f"SELECT {_CONVERSATION_COLUMNS} FROM chat.conversations "
                "WHERE owner_principal_id = %s AND "
                + " AND ".join(clauses)
                + " ORDER BY last_user_activity_at DESC, conversation_id DESC "
                "LIMIT %s", params)
            rows = [dict(r) for r in cur.fetchall()]
        for row in rows:
            if row["lifecycle_state"] != "deleted" and \
                    row["expires_at"] <= now:
                row["lifecycle_state"] = "expired"
        return rows

    def update_conversation(self, tenant_id: str, owner: str,
                            conversation_id: str, *,
                            expected_row_version: Optional[int] = None,
                            title: Any = ..., lifecycle_state:
                            Optional[str] = None) -> Dict[str, Any]:
        """Rename (``title=None`` removes it) and archive/unarchive.
        Archive does not reset retention (D-4)."""
        if lifecycle_state not in (None, "active", "archived"):
            raise d.ValidationFailed("only active or archived can be set")
        with self._tx(tenant_id) as cur:
            row = self._owned(cur, owner, conversation_id, lock=True)
            if (expected_row_version is not None
                    and row["row_version"] != expected_row_version):
                raise d.StateConflict(row_version=row["row_version"])
            sets, params, events = [], [], []
            if title is not ...:
                new_title = d.check_title(title)
                sets += ["title = %s", "title_source = %s"]
                params += [new_title, "manual" if new_title else "none"]
                events.append(("rename", "USER_REQUEST"))
            if lifecycle_state and lifecycle_state != row["lifecycle_state"]:
                sets.append("lifecycle_state = %s")
                params.append(lifecycle_state)
                events.append(("archive" if lifecycle_state == "archived"
                               else "unarchive", "USER_REQUEST"))
            if not sets:
                return row
            cur.execute(
                "UPDATE chat.conversations SET " + ", ".join(sets)
                + ", updated_at = now(), row_version = row_version + 1 "
                "WHERE conversation_id = %s AND owner_principal_id = %s "
                f"RETURNING {_CONVERSATION_COLUMNS}",
                params + [conversation_id, owner])
            out = dict(cur.fetchone())
            for action, reason in events:
                self._event(cur, tenant_id, conversation_id, action, "user",
                            owner, reason)
            return out

    def soft_delete(self, tenant_id: str, owner: str,
                    conversation_id: str, *,
                    grace_days: int = d.PURGE_GRACE_DAYS) -> Dict[str, Any]:
        """Hide now, exclude from model context, purge after the grace
        (D-4).  Repeating it is a no-op."""
        with self._tx(tenant_id) as cur:
            try:
                row = self._owned(cur, owner, conversation_id, lock=True,
                                  allow=("active", "archived", "expired"))
            except d.ConversationInvalid:
                return {"conversation_id": conversation_id,
                        "lifecycle_state": "deleted", "already": True}
            now = self._clock()
            cur.execute(
                "UPDATE chat.conversations SET lifecycle_state = 'deleted', "
                "deleted_at = %s, purge_after = %s, updated_at = now(), "
                "row_version = row_version + 1 WHERE conversation_id = %s "
                "AND owner_principal_id = %s RETURNING purge_after",
                (now, now + timedelta(days=grace_days), conversation_id,
                 owner))
            purge_after = cur.fetchone()["purge_after"]
            self._event(cur, tenant_id, conversation_id, "soft_delete",
                        "user", owner, "USER_REQUEST",
                        {"previous_state": row["lifecycle_state"]})
            return {"conversation_id": conversation_id,
                    "lifecycle_state": "deleted",
                    "purge_after": purge_after, "already": False}

    # -- messages (§8) -----------------------------------------------------

    def append_user_message(
            self, tenant_id: str, owner: str, conversation_id: str,
            content: str, *, idempotency_key: Optional[str] = None,
            kb_ids: Sequence[str] = (), metadata_filters: Sequence = (),
            metadata_filter_mode: Optional[str] = None,
            correlation_id: Optional[str] = None
    ) -> Tuple[Dict[str, Any], bool]:
        """Step 2: lock, allocate the sequence, insert the complete user
        turn, move the activity clock.  Returns ``(message, replayed)``;
        a repeated key with the same content replays the stored turn,
        with different content it is :class:`IdempotencyConflict`."""
        d.check_content(content)
        d.check_idempotency_key(idempotency_key)
        kb = d.check_bounded(list(kb_ids), d.MAX_SNAPSHOT_BYTES, "kb_ids")
        filters = d.check_bounded(list(metadata_filters),
                                  d.MAX_SNAPSHOT_BYTES, "metadata_filters")
        content_sha = d.sha256_text(content)
        fp = d.fingerprint(conversation_id, idempotency_key, content_sha)
        with self._tx(tenant_id) as cur:
            conv = self._owned(cur, owner, conversation_id, lock=True,
                               allow=("active",) + (("archived",)))
            if idempotency_key is not None:
                cur.execute(
                    f"SELECT {_MESSAGE_COLUMNS}, idempotency_fingerprint "
                    "FROM chat.messages WHERE conversation_id = %s "
                    "AND client_idempotency_key = %s",
                    (conversation_id, idempotency_key))
                prior = cur.fetchone()
                if prior is not None:
                    same = prior["idempotency_fingerprint"] == fp
                    self._event(cur, tenant_id, conversation_id,
                                "idempotent_replay" if same
                                else "idempotency_conflict", "user", owner,
                                "CLIENT_RETRY")
                    if not same:
                        raise d.IdempotencyConflict()
                    prior.pop("idempotency_fingerprint", None)
                    return dict(prior), True
            self._expire_leases(cur, conversation_id)
            title = (d.derive_title(content) if conv["message_count"] == 0
                     else None)
            cur.execute(
                "UPDATE chat.conversations SET next_sequence = "
                "next_sequence + 1, message_count = message_count + 1, "
                "lifecycle_state = 'active', last_user_activity_at = %s, "
                "expires_at = %s, updated_at = now(), "
                "title = COALESCE(title, %s), title_source = CASE WHEN "
                "title IS NULL AND %s IS NOT NULL THEN 'derived' ELSE "
                "title_source END WHERE conversation_id = %s "
                "RETURNING next_sequence - 1 AS seq",
                (self._clock(), self._clock()
                 + timedelta(days=conv["retention_days"]),
                 title, title, conversation_id))
            seq = cur.fetchone()["seq"]
            cur.execute(
                "INSERT INTO chat.messages (tenant_id, message_id, "
                "conversation_id, sequence_number, role, content, "
                "content_sha256, status, actor_type, actor_id, "
                "kb_ids_snapshot, metadata_filters_snapshot, "
                "metadata_filter_mode_snapshot, character_count, "
                "client_idempotency_key, idempotency_fingerprint, "
                "audit_correlation_id, completed_at) VALUES (%s, %s, %s, "
                "%s, 'user', %s, %s, 'complete', 'user', %s, %s, %s, %s, "
                "%s, %s, %s, %s, now()) "
                f"RETURNING {_MESSAGE_COLUMNS}",
                (tenant_id, d.new_id("msg"), conversation_id, seq, content,
                 content_sha, owner, Json(kb), Json(filters),
                 metadata_filter_mode, len(content), idempotency_key, fp,
                 correlation_id))
            return dict(cur.fetchone()), False

    def _expire_leases(self, cur, conversation_id: str) -> int:
        """Crash recovery inside one conversation (§8): an open
        completion past its lease becomes failed."""
        cur.execute(
            "UPDATE chat.messages SET status = 'failed', error_code = "
            "'CHAT_COMPLETION_LEASE_EXPIRED', completed_at = now() "
            "WHERE conversation_id = %s AND status IN ('pending', "
            "'streaming') AND lease_expires_at <= %s",
            (conversation_id, self._clock()))
        return cur.rowcount

    def create_pending_assistant(
            self, tenant_id: str, owner: str, conversation_id: str,
            user_message_id: str, *,
            lease_seconds: int = d.COMPLETION_LEASE_SECONDS
    ) -> Tuple[Dict[str, Any], str]:
        """Step 3: the pending completion of a user turn, unique per user
        message.  Returns ``(message, outcome)`` where outcome is
        ``created``, ``complete`` (replay the finished answer) or
        ``resumed`` (an unfinished completion re-leased)."""
        lease = self._clock() + timedelta(seconds=lease_seconds)
        with self._tx(tenant_id) as cur:
            self._owned(cur, owner, conversation_id, lock=True)
            cur.execute(
                "SELECT role FROM chat.messages WHERE message_id = %s "
                "AND conversation_id = %s", (user_message_id,
                                             conversation_id))
            row = cur.fetchone()
            if row is None or row["role"] != "user":
                raise d.ValidationFailed("not a user message of this "
                                         "conversation")
            cur.execute(
                f"SELECT {_MESSAGE_COLUMNS} FROM chat.messages WHERE "
                "completion_of_message_id = %s", (user_message_id,))
            prior = cur.fetchone()
            if prior is not None:
                if prior["status"] == "complete":
                    return dict(prior), "complete"
                cur.execute(
                    "UPDATE chat.messages SET status = 'pending', "
                    "error_code = NULL, content = NULL, "
                    "completed_at = NULL, lease_expires_at = %s "
                    f"WHERE message_id = %s RETURNING {_MESSAGE_COLUMNS}",
                    (lease, prior["message_id"]))
                return dict(cur.fetchone()), "resumed"
            cur.execute(
                "UPDATE chat.conversations SET next_sequence = "
                "next_sequence + 1, message_count = message_count + 1, "
                "updated_at = now() WHERE conversation_id = %s "
                "RETURNING next_sequence - 1 AS seq", (conversation_id,))
            seq = cur.fetchone()["seq"]
            cur.execute(
                "INSERT INTO chat.messages (tenant_id, message_id, "
                "conversation_id, sequence_number, role, status, "
                "actor_type, completion_of_message_id, lease_expires_at) "
                "VALUES (%s, %s, %s, %s, 'assistant', 'pending', "
                "'assistant', %s, %s) "
                f"RETURNING {_MESSAGE_COLUMNS}",
                (tenant_id, d.new_id("msg"), conversation_id, seq,
                 user_message_id, lease))
            return dict(cur.fetchone()), "created"

    def finalize_assistant(
            self, tenant_id: str, owner: str, conversation_id: str,
            assistant_message_id: str, content: str, *,
            structured_payload: Optional[Dict[str, Any]] = None,
            turn_context: Optional[Dict[str, Any]] = None,
            refs: Sequence[d.ResourceRef] = (),
            model_provider: Optional[str] = None,
            model_id: Optional[str] = None,
            prompt_version: Optional[str] = None,
            token_count: Optional[int] = None) -> Dict[str, Any]:
        """Step 5: content, usage, categorical turn context and the typed
        references, atomically.  Only a pending or streaming completion
        can be finalized."""
        d.check_content(content)
        payload = None
        if structured_payload is not None:
            summaries = [d.minimized_tool_summary(s) for s in
                         structured_payload.get("tool_summaries", [])]
            payload = d.check_bounded({"tool_summaries": summaries},
                                      d.MAX_PAYLOAD_BYTES,
                                      "structured_payload")
        context = d.check_bounded(turn_context or {},
                                  d.MAX_TURN_CONTEXT_BYTES, "turn_context")
        refs = [r.validated() for r in refs]
        if len(refs) > d.MAX_REFS_PER_TURN * 8:
            raise d.ValidationFailed("too many references in one turn")
        with self._tx(tenant_id) as cur:
            self._owned(cur, owner, conversation_id, lock=True,
                        allow=("active", "archived", "expired", "deleted"))
            cur.execute(
                "UPDATE chat.messages SET content = %s, content_sha256 = %s, "
                "structured_payload = %s, turn_context = %s, "
                "status = 'complete', model_provider = %s, model_id = %s, "
                "prompt_version = %s, token_count = %s, "
                "character_count = %s, completed_at = now(), "
                "lease_expires_at = NULL WHERE message_id = %s "
                "AND conversation_id = %s AND role = 'assistant' "
                "AND status IN ('pending', 'streaming') "
                f"RETURNING {_MESSAGE_COLUMNS}",
                (content, d.sha256_text(content),
                 Json(payload) if payload is not None else None,
                 Json(context), model_provider, model_id, prompt_version,
                 token_count, len(content), assistant_message_id,
                 conversation_id))
            row = cur.fetchone()
            if row is None:
                raise d.StateConflict("completion is not open")
            for ref in refs:
                cur.execute(
                    "INSERT INTO chat.message_resource_refs (tenant_id, "
                    "ref_id, message_id, conversation_id, tool_name, "
                    "call_id, resource_type, resource_id, safe_summary) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (tenant_id, d.new_id("ref"), assistant_message_id,
                     conversation_id, ref.tool_name, ref.call_id,
                     ref.resource_type, ref.resource_id,
                     Json(ref.safe_summary)))
            return dict(row)

    def fail_assistant(self, tenant_id: str, owner: str,
                       conversation_id: str, assistant_message_id: str,
                       error_code: str, *, cancelled: bool = False,
                       turn_context: Optional[Dict[str, Any]] = None
                       ) -> bool:
        """Step 6: a failed or cancelled completion; partial content is
        never kept.  Spec 059 R-1: an optional categorical turn context
        (planes, families, admission, the interruption) is kept."""
        d.check_error_code(error_code)
        context = (d.check_bounded(turn_context, d.MAX_TURN_CONTEXT_BYTES,
                                   "turn_context")
                   if turn_context else None)
        with self._tx(tenant_id) as cur:
            self._owned(cur, owner, conversation_id,
                        allow=("active", "archived", "expired", "deleted"))
            cur.execute(
                "UPDATE chat.messages SET status = %s, error_code = %s, "
                "content = NULL, completed_at = now(), "
                "lease_expires_at = NULL, "
                "turn_context = COALESCE(%s, turn_context) "
                "WHERE message_id = %s "
                "AND conversation_id = %s AND role = 'assistant' "
                "AND status IN ('pending', 'streaming')",
                ("cancelled" if cancelled else "failed", error_code,
                 Json(context) if context is not None else None,
                 assistant_message_id, conversation_id))
            return cur.rowcount == 1

    def list_messages(self, tenant_id: str, owner: str,
                      conversation_id: str, *, after_sequence: int = 0,
                      limit: int = 50) -> List[Dict[str, Any]]:
        """The visible transcript (I8): user turns and assistant turns of
        every status (a failed turn shows its error code)."""
        with self._tx(tenant_id) as cur:
            self._owned(cur, owner, conversation_id,
                        allow=("active", "archived", "expired"))
            cur.execute(
                f"SELECT {_MESSAGE_COLUMNS} FROM chat.messages WHERE "
                "conversation_id = %s AND role IN ('user', 'assistant') "
                "AND sequence_number > %s ORDER BY sequence_number LIMIT %s",
                (conversation_id, max(0, int(after_sequence)),
                 max(1, min(int(limit), 200)) + 1))
            return [dict(r) for r in cur.fetchall()]

    def message_refs(self, tenant_id: str, owner: str,
                     conversation_id: str,
                     message_ids: Sequence[str]) -> List[Dict[str, Any]]:
        with self._tx(tenant_id) as cur:
            self._owned(cur, owner, conversation_id,
                        allow=("active", "archived", "expired"))
            cur.execute(
                "SELECT message_id, tool_name, call_id, resource_type, "
                "resource_id, safe_summary FROM chat.message_resource_refs "
                "WHERE conversation_id = %s AND message_id = ANY(%s) "
                "ORDER BY created_at, ref_id",
                (conversation_id, list(message_ids)))
            return [dict(r) for r in cur.fetchall()]

    def reset_context(self, tenant_id: str, owner: str,
                      conversation_id: str) -> Dict[str, Any]:
        """Model context restarts after the current last turn; the visible
        transcript is unchanged (I8)."""
        with self._tx(tenant_id) as cur:
            self._owned(cur, owner, conversation_id, lock=True)
            cur.execute(
                "SELECT COALESCE(max(sequence_number), 0) AS seq FROM "
                "chat.messages WHERE conversation_id = %s",
                (conversation_id,))
            after = cur.fetchone()["seq"]
            reset_id = d.new_id("rst")
            cur.execute(
                "INSERT INTO chat.context_resets (tenant_id, reset_id, "
                "conversation_id, after_sequence, created_by) VALUES "
                "(%s, %s, %s, %s, %s)",
                (tenant_id, reset_id, conversation_id, after, owner))
            self._event(cur, tenant_id, conversation_id, "reset_context",
                        "user", owner, "USER_REQUEST")
            return {"conversation_id": conversation_id,
                    "reset_id": reset_id, "after_sequence": after}

    def record_export(self, tenant_id: str, owner: str,
                      conversation_id: str, fmt: str, message_count: int
                      ) -> None:
        with self._tx(tenant_id) as cur:
            self._owned(cur, owner, conversation_id,
                        allow=("active", "archived", "expired"))
            self._event(cur, tenant_id, conversation_id, "export", "user",
                        owner, "USER_REQUEST",
                        {"format": fmt, "message_count": message_count})

    # -- history DTO (§10) -------------------------------------------------

    def history_context(self, tenant_id: str, owner: str,
                        conversation_id: str, *,
                        before_sequence: Optional[int] = None,
                        max_messages: int = 12
                        ) -> d.ConversationHistoryContext:
        """The authoritative DTO: complete user and assistant turns of an
        active or archived owned conversation, after the latest reset,
        before ``before_sequence`` (the current turn), at most
        ``max_messages`` recent turns, never splitting an exchange."""
        with self._tx(tenant_id) as cur:
            conv = self._owned(cur, owner, conversation_id)
            cur.execute(
                "SELECT COALESCE(max(after_sequence), 0) AS seq FROM "
                "chat.context_resets WHERE conversation_id = %s",
                (conversation_id,))
            reset_after = int(cur.fetchone()["seq"])
            upper = before_sequence if before_sequence is not None else \
                2 ** 62
            # A user turn counts only with its complete answer, and an
            # answer only with its user turn: exchanges are never split.
            cur.execute(
                "SELECT u.message_id AS u_id, u.sequence_number AS u_seq, "
                "u.content AS u_content, u.kb_ids_snapshot AS u_kb, "
                "a.message_id AS a_id, a.sequence_number AS a_seq, "
                "a.content AS a_content, a.structured_payload AS a_payload, "
                "a.turn_context AS a_context FROM chat.messages u "
                "JOIN chat.messages a ON a.completion_of_message_id = "
                "u.message_id AND a.tenant_id = u.tenant_id "
                "WHERE u.conversation_id = %s AND u.role = 'user' "
                "AND a.status = 'complete' AND u.sequence_number > %s "
                "AND a.sequence_number < %s "
                "ORDER BY u.sequence_number DESC",
                (conversation_id, reset_after, upper))
            exchanges = cur.fetchall()
            interrupted = self._latest_interruption(
                cur, conversation_id, reset_after, upper)
        keep = exchanges[:max(0, max_messages // 2)]
        dropped = exchanges[len(keep):]
        keep.reverse()
        turns: List[d.HistoryTurn] = []
        for ex in keep:
            turns.append(d.HistoryTurn(
                message_id=ex["u_id"], sequence_number=ex["u_seq"],
                role="user", content=ex["u_content"],
                kb_ids_snapshot=tuple(ex["u_kb"] or ())))
            payload = ex["a_payload"] or {}
            turns.append(d.HistoryTurn(
                message_id=ex["a_id"], sequence_number=ex["a_seq"],
                role="assistant", content=ex["a_content"],
                tool_summaries=tuple(payload.get("tool_summaries", [])),
                turn_context=dict(ex["a_context"] or {})))
        ids = [t.message_id for t in turns]
        refs: List[Dict[str, str]] = []
        seen = set()
        for t in turns:
            for s in t.tool_summaries:
                for ref in s.get("refs", []):
                    key = (ref["type"], ref["id"])
                    if key not in seen:
                        seen.add(key)
                        refs.append({"type": ref["type"], "id": ref["id"]})
        drop_ranges: Tuple[Tuple[int, int], ...] = ()
        if dropped:
            drop_ranges = ((min(x["u_seq"] for x in dropped),
                            max(x["a_seq"] for x in dropped)),)
        return d.ConversationHistoryContext(
            conversation_id=conversation_id, tenant_id=tenant_id,
            owner_principal_id=owner,
            policy_version=conv["history_policy_version"],
            turns=tuple(turns), included_message_ids=tuple(ids),
            dropped_sequence_ranges=drop_ranges,
            reset_after_sequence=reset_after,
            summary_version=conv["summary_version"], summary_text=None,
            refs=tuple(refs[:d.MAX_REFS_PER_TURN * 2]),
            lineage_id=d.history_lineage_id(
                conversation_id, ids, conv["history_policy_version"]),
            interrupted=interrupted)

    @staticmethod
    def _latest_interruption(cur, conversation_id: str, reset_after: int,
                             upper: int) -> Optional[Dict[str, Any]]:
        """Spec 059: the latest exchange before the current turn, if its
        answer was interrupted.  The request is the one named by the
        interruption record (a chain of resumes), else the exchange's
        own user message."""
        cur.execute(
            "SELECT u.message_id AS u_id, u.sequence_number AS u_seq, "
            "u.content AS u_content, a.message_id AS a_id, "
            "a.sequence_number AS a_seq, a.status AS a_status, "
            "a.error_code AS a_error, a.turn_context AS a_context "
            "FROM chat.messages u JOIN chat.messages a ON "
            "a.completion_of_message_id = u.message_id AND a.tenant_id = "
            "u.tenant_id WHERE u.conversation_id = %s AND u.role = 'user' "
            "AND u.sequence_number > %s AND a.sequence_number < %s "
            "AND a.status IN ('complete', 'failed', 'cancelled') "
            "ORDER BY a.sequence_number DESC LIMIT 1",
            (conversation_id, reset_after, upper))
        row = cur.fetchone()
        if row is None:
            return None
        context = dict(row["a_context"] or {})
        record = context.get("interrupted")
        if row["a_status"] == "complete" and not record:
            return None
        request = {"message_id": row["u_id"],
                   "sequence_number": row["u_seq"],
                   "content": row["u_content"]}
        wanted = (record or {}).get("request_message_id") \
            if isinstance(record, dict) else None
        if wanted and wanted != row["u_id"]:
            cur.execute(
                "SELECT message_id, sequence_number, content FROM "
                "chat.messages WHERE conversation_id = %s AND message_id = "
                "%s AND role = 'user' AND sequence_number > %s",
                (conversation_id, wanted, reset_after))
            found = cur.fetchone()
            if found is not None:
                request = {"message_id": found["message_id"],
                           "sequence_number": found["sequence_number"],
                           "content": found["content"]}
        return {"assistant_message_id": row["a_id"],
                "sequence_number": row["a_seq"],
                "status": row["a_status"], "error_code": row["a_error"],
                "turn_context": context, "request": request,
                "latest_user_message_id": row["u_id"]}

    # -- privileged maintenance (Phase 6 jobs build on these) -------------

    def sweep_expired_leases(self) -> int:
        with self._tx(privileged=True) as cur:
            cur.execute(
                "UPDATE chat.messages SET status = 'failed', error_code = "
                "'CHAT_COMPLETION_LEASE_EXPIRED', completed_at = now() "
                "WHERE status IN ('pending', 'streaming') "
                "AND lease_expires_at <= %s", (self._clock(),))
            return cur.rowcount
