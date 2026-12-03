# SPDX-License-Identifier: Apache-2.0
"""Change sets and their items (Spec 052 §4, §6)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, Iterable, List, Optional, Tuple

from retriva.change_sets.operations import ItemResult


class SetStatus(str, Enum):
    OPEN = "OPEN"
    COMMITTING = "COMMITTING"
    COMMITTED = "COMMITTED"
    PARTIALLY_COMMITTED = "PARTIALLY_COMMITTED"
    DISCARDED = "DISCARDED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"


TERMINAL_STATUSES = frozenset({
    SetStatus.COMMITTED, SetStatus.PARTIALLY_COMMITTED, SetStatus.DISCARDED,
    SetStatus.EXPIRED, SetStatus.FAILED})


@dataclass
class ChangeItem:
    item_id: str
    change_set_id: str
    position: int
    operation_id: str
    title: str
    args: Dict[str, Any]
    preview: Dict[str, Any]
    preconditions: Dict[str, str]
    target_label: Optional[str]
    warnings: Tuple[str, ...]
    permission: str
    effect: str
    destructive: bool
    reversibility: str
    proposer_id: str
    can_commit_proposer: bool
    result: ItemResult = ItemResult.PENDING
    result_detail: str = ""
    result_data: Dict[str, Any] = field(default_factory=dict)
    committed_by: Optional[str] = None
    resolved_at: Optional[datetime] = None

    @property
    def needs_target_confirmation(self) -> bool:
        """Destructive or irreversible items need the second step that
        names the target (Spec 052 OP-6)."""
        return self.destructive or self.reversibility == "IRREVERSIBLE"


@dataclass
class ChangeSet:
    change_set_id: str
    tenant_id: str
    session_id: str
    created_by: str
    status: SetStatus
    created_at: datetime
    expires_at: datetime
    items: List[ChangeItem] = field(default_factory=list)
    committed_by: Optional[str] = None
    committed_at: Optional[datetime] = None
    last_commit_hash: Optional[str] = None

    def pending_items(self) -> List[ChangeItem]:
        return [i for i in self.items if i.result is ItemResult.PENDING]

    def item(self, item_id: str) -> Optional[ChangeItem]:
        return next((i for i in self.items if i.item_id == item_id), None)


def preview_hash(items: Iterable[ChangeItem]) -> str:
    """SHA-256 over exactly what the committer sees for the PENDING items,
    in order.  A commit carries it; any difference refuses the commit
    (Spec 052 §6, D-5)."""
    canonical = [
        {"item_id": i.item_id, "operation_id": i.operation_id,
         "title": i.title, "preview": i.preview,
         "preconditions": i.preconditions, "target_label": i.target_label,
         "warnings": list(i.warnings), "destructive": i.destructive,
         "reversibility": i.reversibility}
        for i in sorted(items, key=lambda x: x.position)
        if i.result is ItemResult.PENDING]
    blob = json.dumps(canonical, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()
