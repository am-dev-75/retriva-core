# SPDX-License-Identifier: Apache-2.0
"""Change-set storage (Spec 052 §6).

:class:`InMemoryChangeSetStore` serves unit tests and runs with the same
semantics as :class:`retriva.change_sets.postgres.PostgresChangeSetStore`,
the production store (tenant-isolated by forced row-level security).

Every method is scoped to one tenant; ``expire_due`` is the only
cross-tenant operation and is privileged.
"""

from __future__ import annotations

import copy
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional, Protocol

from retriva.change_sets.domain import ChangeItem, ChangeSet, SetStatus
from retriva.change_sets.operations import ItemResult


class ChangeSetStore(Protocol):
    def open_for_session(self, tenant_id: str,
                         session_id: str) -> Optional[ChangeSet]: ...

    def create(self, change_set: ChangeSet) -> None: ...

    def add_item(self, tenant_id: str, item: ChangeItem) -> None: ...

    def remove_item(self, tenant_id: str, change_set_id: str,
                    item_id: str) -> bool: ...

    def get(self, tenant_id: str, change_set_id: str) -> Optional[ChangeSet]: ...

    def list_sets(self, tenant_id: str, limit: int = 50,
                  session_id: Optional[str] = None) -> List[ChangeSet]: ...

    def transition(self, tenant_id: str, change_set_id: str,
                   from_status: SetStatus, to_status: SetStatus,
                   **fields: Any) -> bool: ...

    def record_result(self, tenant_id: str, change_set_id: str,
                      item_id: str, result: ItemResult, detail: str,
                      data: Dict[str, Any], committed_by: str,
                      at: datetime) -> None: ...

    def expire_due(self, now: datetime) -> int: ...


class InMemoryChangeSetStore:
    def __init__(self) -> None:
        self._sets: Dict[str, ChangeSet] = {}
        self._lock = threading.Lock()

    def _visible(self, tenant_id: str, change_set_id: str) -> Optional[ChangeSet]:
        cs = self._sets.get(change_set_id)
        return cs if cs is not None and cs.tenant_id == tenant_id else None

    def open_for_session(self, tenant_id, session_id):
        with self._lock:
            for cs in self._sets.values():
                if (cs.tenant_id == tenant_id and cs.session_id == session_id
                        and cs.status is SetStatus.OPEN):
                    return copy.deepcopy(cs)
        return None

    def create(self, change_set):
        with self._lock:
            if change_set.change_set_id in self._sets:
                raise ValueError("change set exists")
            self._sets[change_set.change_set_id] = copy.deepcopy(change_set)

    def add_item(self, tenant_id, item):
        with self._lock:
            cs = self._visible(tenant_id, item.change_set_id)
            if cs is None or cs.status is not SetStatus.OPEN:
                raise ValueError("change set is not open")
            cs.items.append(copy.deepcopy(item))

    def remove_item(self, tenant_id, change_set_id, item_id):
        with self._lock:
            cs = self._visible(tenant_id, change_set_id)
            if cs is None or cs.status is not SetStatus.OPEN:
                return False
            before = len(cs.items)
            cs.items = [i for i in cs.items if not (
                i.item_id == item_id and i.result is ItemResult.PENDING)]
            return len(cs.items) < before

    def get(self, tenant_id, change_set_id):
        with self._lock:
            cs = self._visible(tenant_id, change_set_id)
            return copy.deepcopy(cs) if cs is not None else None

    def list_sets(self, tenant_id, limit=50, session_id=None):
        with self._lock:
            sets = [copy.deepcopy(cs) for cs in self._sets.values()
                    if cs.tenant_id == tenant_id
                    and (session_id is None or cs.session_id == session_id)]
        return sorted(sets, key=lambda c: c.created_at, reverse=True)[:limit]

    def transition(self, tenant_id, change_set_id, from_status, to_status,
                   **fields):
        with self._lock:
            cs = self._visible(tenant_id, change_set_id)
            if cs is None or cs.status is not from_status:
                return False
            cs.status = to_status
            for key, value in fields.items():
                setattr(cs, key, value)
            return True

    def record_result(self, tenant_id, change_set_id, item_id, result,
                      detail, data, committed_by, at):
        with self._lock:
            cs = self._visible(tenant_id, change_set_id)
            item = cs.item(item_id) if cs is not None else None
            if item is None:
                raise KeyError(item_id)
            item.result = ItemResult(result)
            item.result_detail = detail
            item.result_data = dict(data)
            item.committed_by = committed_by
            item.resolved_at = at

    def expire_due(self, now):
        count = 0
        with self._lock:
            for cs in self._sets.values():
                if cs.status is SetStatus.OPEN and cs.expires_at <= now:
                    cs.status = SetStatus.EXPIRED
                    count += 1
        return count
