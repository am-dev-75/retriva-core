# SPDX-License-Identifier: Apache-2.0
"""PostgreSQL change-set store (Spec 052 §6; ADR-051 Decision 5).

Each operation opens one connection as the Core runtime role, sets the
tenant with ``SET LOCAL``, runs guarded statements and commits; on error
everything rolls back.  ``expire_due`` runs on the migrator connection
with the controlled GUC ``app.change_sets_privileged_expiry``.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional

import psycopg2
from psycopg2.extras import Json, RealDictCursor

from retriva.change_sets.domain import ChangeItem, ChangeSet, SetStatus
from retriva.change_sets.operations import ItemResult
from retriva.infrastructure.postgres.tenant import set_tenant_context

_PRIVILEGED_EXPIRY_GUC = "app.change_sets_privileged_expiry"
_SET_FIELDS = {"committed_by", "committed_at", "last_commit_hash"}


class PostgresChangeSetStore:
    def __init__(self, settings) -> None:
        self._settings = settings

    @contextmanager
    def _tx(self, tenant_id: Optional[str] = None, *,
            privileged: bool = False) -> Iterator[Any]:
        conn = psycopg2.connect(**self._settings.connection_kwargs(
            "migrator" if privileged else "core"))
        try:
            with conn:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    if tenant_id is not None:
                        set_tenant_context(cur, tenant_id)
                    if privileged:
                        cur.execute("SELECT set_config(%s, 'granted', true)",
                                    (_PRIVILEGED_EXPIRY_GUC,))
                    yield cur
        finally:
            conn.close()

    # -- mapping -----------------------------------------------------------

    @staticmethod
    def _item(row: Dict[str, Any]) -> ChangeItem:
        return ChangeItem(
            item_id=row["item_id"], change_set_id=row["change_set_id"],
            position=row["position"], operation_id=row["operation_id"],
            title=row["title"], args=row["args"], preview=row["preview"],
            preconditions=row["preconditions"],
            target_label=row["target_label"],
            warnings=tuple(row["warnings"] or ()),
            permission=row["permission"], effect=row["effect"],
            destructive=row["destructive"],
            reversibility=row["reversibility"],
            proposer_id=row["proposer_id"],
            can_commit_proposer=row["can_commit_proposer"],
            result=ItemResult(row["result"]),
            result_detail=row["result_detail"],
            result_data=row["result_data"] or {},
            committed_by=row["committed_by"],
            resolved_at=row["resolved_at"])

    def _load(self, cur, row: Optional[Dict[str, Any]]) -> Optional[ChangeSet]:
        if row is None:
            return None
        cur.execute(
            "SELECT * FROM change_sets.items WHERE change_set_id = %s "
            "ORDER BY position", (row["change_set_id"],))
        items = [self._item(r) for r in cur.fetchall()]
        return ChangeSet(
            change_set_id=row["change_set_id"], tenant_id=row["tenant_id"],
            session_id=row["session_id"], created_by=row["created_by"],
            status=SetStatus(row["status"]), created_at=row["created_at"],
            expires_at=row["expires_at"], items=items,
            committed_by=row["committed_by"],
            committed_at=row["committed_at"],
            last_commit_hash=row["last_commit_hash"])

    # -- store protocol ------------------------------------------------------

    def open_for_session(self, tenant_id, session_id):
        with self._tx(tenant_id) as cur:
            cur.execute(
                "SELECT * FROM change_sets.sets WHERE session_id = %s "
                "AND status = 'OPEN'", (session_id,))
            return self._load(cur, cur.fetchone())

    def create(self, change_set):
        with self._tx(change_set.tenant_id) as cur:
            cur.execute(
                "INSERT INTO change_sets.sets (change_set_id, tenant_id, "
                "session_id, created_by, status, created_at, expires_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (change_set.change_set_id, change_set.tenant_id,
                 change_set.session_id, change_set.created_by,
                 change_set.status.value, change_set.created_at,
                 change_set.expires_at))

    def add_item(self, tenant_id, item):
        with self._tx(tenant_id) as cur:
            cur.execute(
                "SELECT status FROM change_sets.sets WHERE change_set_id = %s "
                "FOR UPDATE", (item.change_set_id,))
            row = cur.fetchone()
            if row is None or row["status"] != SetStatus.OPEN.value:
                raise ValueError("change set is not open")
            cur.execute(
                "INSERT INTO change_sets.items (item_id, change_set_id, "
                "tenant_id, position, operation_id, title, args, preview, "
                "preconditions, target_label, warnings, permission, effect, "
                "destructive, reversibility, proposer_id, "
                "can_commit_proposer) VALUES (%s, %s, %s, %s, %s, %s, %s, "
                "%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (item.item_id, item.change_set_id, tenant_id, item.position,
                 item.operation_id, item.title, Json(item.args),
                 Json(item.preview), Json(item.preconditions),
                 item.target_label, Json(list(item.warnings)),
                 item.permission, item.effect, item.destructive,
                 item.reversibility, item.proposer_id,
                 item.can_commit_proposer))

    def remove_item(self, tenant_id, change_set_id, item_id):
        with self._tx(tenant_id) as cur:
            cur.execute(
                "DELETE FROM change_sets.items i USING change_sets.sets s "
                "WHERE i.change_set_id = s.change_set_id "
                "AND s.change_set_id = %s AND s.status = 'OPEN' "
                "AND i.item_id = %s AND i.result = 'PENDING'",
                (change_set_id, item_id))
            return cur.rowcount == 1

    def get(self, tenant_id, change_set_id):
        with self._tx(tenant_id) as cur:
            cur.execute("SELECT * FROM change_sets.sets "
                        "WHERE change_set_id = %s", (change_set_id,))
            return self._load(cur, cur.fetchone())

    def list_sets(self, tenant_id, limit=50, session_id=None):
        with self._tx(tenant_id) as cur:
            cur.execute("SELECT * FROM change_sets.sets "
                        "WHERE (%s::text IS NULL OR session_id = %s) "
                        "ORDER BY created_at DESC LIMIT %s",
                        (session_id, session_id,
                         max(1, min(int(limit), 200))))
            rows = cur.fetchall()
            return [self._load(cur, r) for r in rows]

    def transition(self, tenant_id, change_set_id, from_status, to_status,
                   **fields):
        unknown = set(fields) - _SET_FIELDS
        if unknown:
            raise ValueError(f"unknown fields {sorted(unknown)}")
        assignments = ", ".join(f"{name} = %s" for name in fields)
        sql = ("UPDATE change_sets.sets SET status = %s, updated_at = now()"
               + (f", {assignments}" if assignments else "")
               + " WHERE change_set_id = %s AND status = %s")
        with self._tx(tenant_id) as cur:
            cur.execute(sql, (to_status.value, *fields.values(),
                              change_set_id, from_status.value))
            return cur.rowcount == 1

    def record_result(self, tenant_id, change_set_id, item_id, result,
                      detail, data, committed_by, at):
        with self._tx(tenant_id) as cur:
            cur.execute(
                "UPDATE change_sets.items SET result = %s, "
                "result_detail = %s, result_data = %s, committed_by = %s, "
                "resolved_at = %s WHERE change_set_id = %s AND item_id = %s",
                (ItemResult(result).value, (detail or "")[:512],
                 Json(dict(data or {})), committed_by, at, change_set_id,
                 item_id))
            if cur.rowcount != 1:
                raise KeyError(item_id)

    def expire_due(self, now: datetime) -> int:
        with self._tx(privileged=True) as cur:
            cur.execute(
                "UPDATE change_sets.sets SET status = 'EXPIRED', "
                "updated_at = now() WHERE status = 'OPEN' "
                "AND expires_at <= %s", (now,))
            return cur.rowcount
