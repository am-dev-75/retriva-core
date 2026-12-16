# SPDX-License-Identifier: Apache-2.0
"""The change-set service (Spec 052 §6, §8; ADR-051).

``propose`` prepares a change (read-only) and appends it to the
session's OPEN change set.  ``commit`` is the only path to ``apply``: it
binds to the previews the committer saw (preview hash), checks the
committer's permission per item, re-checks preconditions through the
module, applies the selected items in order, and stops at the first
module failure.  Items not committed stay PENDING in the OPEN set.
"""

from __future__ import annotations

import threading
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from retriva.change_sets.domain import (
    TERMINAL_STATUSES,
    ChangeItem,
    ChangeSet,
    SetStatus,
    preview_hash,
)
from retriva.change_sets.operations import (
    ApplyResult,
    CommitContext,
    ItemResult,
    OperationRegistry,
    PreparationInvalid,
    PrepareContext,
    PreparedChange,
    TargetAmbiguous,
)
from retriva.change_sets.store import ChangeSetStore
from retriva.logger import get_logger

_log = get_logger(__name__)

DEFAULT_TTL = timedelta(hours=24)          # Spec 052 OP-4
MAX_ITEMS = 50

# The byte limits of the item columns (V001 CHECK constraints).  A
# prepared change over a limit is refused as INVALID before anything is
# stored, instead of failing in the database.
COLUMN_LIMITS = {"args": 16384, "preview": 65536, "preconditions": 8192,
                 "warnings": 8192}


def _json_bytes(value: Any) -> int:
    import json
    return len(json.dumps(value, default=str).encode("utf-8"))


def _check_sizes(clean: Dict[str, Any], prepared: PreparedChange) -> None:
    """Refuse a prepared change whose stored form exceeds a column limit.

    For a row preview the message names the number of rows per change
    that fits, so the assistant can split the change.
    """
    sizes = {"args": _json_bytes(clean),
             "preview": _json_bytes(dict(prepared.preview)),
             "preconditions": _json_bytes(dict(prepared.preconditions)),
             "warnings": _json_bytes(list(prepared.warnings))}
    for column, size in sizes.items():
        limit = COLUMN_LIMITS[column]
        if size <= limit:
            continue
        rows = prepared.preview.get("rows") if column == "preview" else None
        if isinstance(rows, list) and len(rows) > 1:
            fit = max(1, int(len(rows) * limit * 0.9 / size))
            raise PreparationInvalid(
                f"The preview of these {len(rows)} rows is too large to "
                f"store ({size} bytes, limit {limit}). Propose at most "
                f"{fit} rows per change and split the rest into further "
                "changes; nothing was prepared.")
        raise PreparationInvalid(
            f"The change is too large to store: its {column} is {size} "
            f"bytes, limit {limit}. Make it smaller; nothing was prepared.")


class ChangeSetError(Exception):
    code = "change_set_error"


class ChangeSetNotFound(ChangeSetError):
    code = "change_set_not_found"


class ChangeSetNotOpen(ChangeSetError):
    code = "change_set_not_open"


class ChangeSetExpired(ChangeSetError):
    code = "change_set_expired"


class PreviewHashMismatch(ChangeSetError):
    code = "preview_hash_mismatch"


class TargetConfirmationRequired(ChangeSetError):
    code = "target_confirmation_required"

    def __init__(self, item_ids: List[str]):
        super().__init__("destructive or irreversible items need the "
                         "target confirmation")
        self.item_ids = item_ids


class UnknownItems(ChangeSetError):
    code = "unknown_items"


class TooManyItems(ChangeSetError):
    code = "too_many_items"


#: Who may commit an item: ``checker(principal_id, permission) -> bool``.
PermissionChecker = Callable[[str, str], bool]


def _item_destructive(declared: bool, item: Optional[bool]) -> bool:
    """Spec 061 R-6: a destructive declaration may mark a routine item
    non-destructive; nothing may make a destructive item routine
    otherwise."""
    if item is None:
        return declared
    return bool(item) if declared else (declared or bool(item))


def default_role_checker(granted: Iterable[str] = ("*",)) -> PermissionChecker:
    """The default role before Entra (Spec 052 OP-1): every permission
    (``*``), or an explicit list; ``<module>:*`` grants a whole module."""
    grants = frozenset(granted)

    def check(principal_id: str, permission: str) -> bool:
        if not principal_id:
            return False
        module = permission.split(":", 1)[0]
        return ("*" in grants or permission in grants
                or f"{module}:*" in grants)
    return check


@dataclass(frozen=True)
class ProposalOutcome:
    change_set: ChangeSet
    item: ChangeItem


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ChangeSetService:
    def __init__(self, store: ChangeSetStore, registry: OperationRegistry,
                 permission_checker: PermissionChecker, *,
                 ttl: timedelta = DEFAULT_TTL,
                 clock: Callable[[], datetime] = _utcnow) -> None:
        self._store = store
        self._registry = registry
        self._can = permission_checker
        self._ttl = ttl
        self._clock = clock
        self._counters: Counter = Counter()
        self._lock = threading.Lock()

    # -- counters (content-free, §10) -------------------------------------

    def _count(self, key: str) -> None:
        with self._lock:
            self._counters[key] += 1

    def counters(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._counters)

    # -- reading -----------------------------------------------------------

    def _live(self, change_set: Optional[ChangeSet]) -> Optional[ChangeSet]:
        """Expire an OPEN set past its deadline on access."""
        if (change_set is not None and change_set.status is SetStatus.OPEN
                and change_set.expires_at <= self._clock()):
            self._store.transition(change_set.tenant_id,
                                   change_set.change_set_id,
                                   SetStatus.OPEN, SetStatus.EXPIRED)
            change_set.status = SetStatus.EXPIRED
        return change_set

    def current(self, tenant_id: str, session_id: str) -> Optional[ChangeSet]:
        cs = self._live(self._store.open_for_session(tenant_id, session_id))
        return cs if cs is not None and cs.status is SetStatus.OPEN else None

    def get(self, tenant_id: str, change_set_id: str) -> ChangeSet:
        cs = self._live(self._store.get(tenant_id, change_set_id))
        if cs is None:
            raise ChangeSetNotFound(change_set_id)
        return cs

    def list_sets(self, tenant_id: str, limit: int = 50,
                  session_id: Optional[str] = None) -> List[ChangeSet]:
        # Spec 065 revision 1: the sets of one conversation.
        return self._store.list_sets(tenant_id, limit, session_id)

    def preview_hash_of(self, change_set: ChangeSet) -> str:
        return preview_hash(change_set.items)

    def declarations(self):
        return self._registry.declarations()

    def can(self, principal_id: str, permission: str) -> bool:
        """Whether a principal holds a permission (shown to each viewer
        as ``can_commit``; enforced again at commit)."""
        return bool(self._can(principal_id, permission))

    # -- proposing (never applies) -----------------------------------------

    def propose(self, *, tenant_id: str, session_id: str, principal_id: str,
                operation_id: str, args: Dict[str, Any]) -> ProposalOutcome:
        """Prepare one change and append it to the session's OPEN set.

        Raises :class:`TargetAmbiguous` or :class:`PreparationInvalid`
        with no item added.
        """
        operation = self._registry.get(operation_id)
        decl = operation.declaration
        try:
            clean = decl.validate_args(args)
            prepared = operation.prepare(clean, PrepareContext(
                tenant_id=tenant_id, principal_id=principal_id,
                session_id=session_id))
        except TargetAmbiguous:
            self._count(f"proposal:{operation_id}:TARGET_AMBIGUOUS")
            raise
        except PreparationInvalid:
            self._count(f"proposal:{operation_id}:INVALID")
            raise
        if not isinstance(prepared, PreparedChange):
            raise TypeError(f"{operation_id}: prepare must return "
                            "PreparedChange")
        try:
            _check_sizes(clean, prepared)
        except PreparationInvalid:
            self._count(f"proposal:{operation_id}:INVALID")
            raise
        cs = self.current(tenant_id, session_id)
        if cs is None:
            now = self._clock()
            cs = ChangeSet(change_set_id=f"cs_{uuid.uuid4().hex}",
                           tenant_id=tenant_id, session_id=session_id,
                           created_by=principal_id, status=SetStatus.OPEN,
                           created_at=now, expires_at=now + self._ttl)
            self._store.create(cs)
        if len(cs.pending_items()) >= MAX_ITEMS:
            raise TooManyItems(f"at most {MAX_ITEMS} pending changes")
        item = ChangeItem(
            item_id=f"ci_{uuid.uuid4().hex}",
            change_set_id=cs.change_set_id,
            position=max((i.position for i in cs.items), default=0) + 1,
            operation_id=operation_id, title=prepared.title,
            args=clean, preview=dict(prepared.preview),
            preconditions=dict(prepared.preconditions),
            target_label=prepared.target_label,
            warnings=tuple(prepared.warnings),
            permission=decl.permission, effect=decl.effect.value,
            destructive=_item_destructive(decl.destructive,
                                          prepared.destructive),
            reversibility=decl.reversibility.value,
            proposer_id=principal_id,
            can_commit_proposer=bool(self._can(principal_id,
                                               decl.permission)))
        self._store.add_item(tenant_id, item)
        self._count(f"proposal:{operation_id}:PREPARED")
        return ProposalOutcome(self.get(tenant_id, cs.change_set_id), item)

    def remove_item(self, tenant_id: str, change_set_id: str,
                    item_id: str) -> ChangeSet:
        cs = self.get(tenant_id, change_set_id)
        if cs.status is not SetStatus.OPEN:
            raise ChangeSetNotOpen(change_set_id)
        if not self._store.remove_item(tenant_id, change_set_id, item_id):
            raise UnknownItems([item_id])
        return self.get(tenant_id, change_set_id)

    def discard(self, tenant_id: str, change_set_id: str) -> ChangeSet:
        cs = self.get(tenant_id, change_set_id)
        if not self._store.transition(tenant_id, change_set_id,
                                      SetStatus.OPEN, SetStatus.DISCARDED):
            raise ChangeSetNotOpen(change_set_id)
        return self.get(tenant_id, cs.change_set_id)

    # -- committing (the only path to apply) -------------------------------

    def commit(self, *, tenant_id: str, change_set_id: str,
               committer_id: str, preview_hash_seen: str,
               item_ids: Optional[Sequence[str]] = None,
               target_confirmations: Sequence[str] = ()) -> ChangeSet:
        cs = self.get(tenant_id, change_set_id)
        if cs.status is SetStatus.EXPIRED:
            raise ChangeSetExpired(change_set_id)
        if cs.status in TERMINAL_STATUSES or cs.status is not SetStatus.OPEN:
            # Idempotent replay of the commit that closed the set.
            if (cs.status is not SetStatus.COMMITTING
                    and cs.last_commit_hash == preview_hash_seen):
                return cs
            raise ChangeSetNotOpen(change_set_id)
        if cs.last_commit_hash == preview_hash_seen and (
                item_ids is None or all(
                    (cs.item(i) is not None
                     and cs.item(i).result is not ItemResult.PENDING)
                    for i in item_ids)):
            # Idempotent replay of an earlier commit of selected items:
            # those items are resolved; nothing is applied again.
            return cs
        if preview_hash(cs.items) != preview_hash_seen:
            raise PreviewHashMismatch(change_set_id)

        pending = cs.pending_items()
        if item_ids is not None and not item_ids:
            raise UnknownItems([])
        if item_ids is None:
            selected = pending
        else:
            by_id = {i.item_id: i for i in pending}
            unknown = [i for i in item_ids if i not in by_id]
            if unknown:
                raise UnknownItems(unknown)
            selected = [by_id[i] for i in item_ids]
            selected.sort(key=lambda x: x.position)
        unconfirmed = [i.item_id for i in selected
                       if i.needs_target_confirmation
                       and i.target_label not in set(target_confirmations)]
        if unconfirmed:
            raise TargetConfirmationRequired(unconfirmed)

        if not self._store.transition(tenant_id, change_set_id,
                                      SetStatus.OPEN, SetStatus.COMMITTING):
            raise ChangeSetNotOpen(change_set_id)   # a concurrent commit
        try:
            for item in selected:
                outcome = self._apply_one(cs, item, committer_id,
                                          preview_hash_seen)
                self._store.record_result(
                    tenant_id, change_set_id, item.item_id, outcome.outcome,
                    outcome.detail, outcome.result, committer_id,
                    self._clock())
                self._count(f"commit_item:{outcome.outcome.value}")
                if outcome.outcome is ItemResult.FAILED:
                    break       # stop at the first module failure (§6)
        finally:
            after = self._store.get(tenant_id, change_set_id)
            final = self._final_status(after)
            self._store.transition(
                tenant_id, change_set_id, SetStatus.COMMITTING, final,
                committed_by=committer_id, committed_at=self._clock(),
                last_commit_hash=preview_hash_seen)
        self._count(f"commit:{final.value}")
        return self.get(tenant_id, change_set_id)

    def _apply_one(self, cs: ChangeSet, item: ChangeItem, committer_id: str,
                   hash_seen: str) -> ApplyResult:
        if not self._can(committer_id, item.permission):
            return ApplyResult(ItemResult.DENIED,
                               f"missing permission {item.permission}")
        try:
            operation = self._registry.get(item.operation_id)
            result = operation.apply(item, CommitContext(
                tenant_id=cs.tenant_id, change_set_id=cs.change_set_id,
                item_id=item.item_id, proposer_id=item.proposer_id,
                committer_id=committer_id, preview_hash=hash_seen,
                has_permission=lambda perm: bool(
                    self._can(committer_id, perm))))
        except Exception as exc:  # noqa: BLE001 — a failed item, not a crash
            _log.warning(f"change_set_apply_failed operation="
                         f"{item.operation_id} error={type(exc).__name__}")
            return ApplyResult(ItemResult.FAILED, type(exc).__name__)
        if not isinstance(result, ApplyResult):
            return ApplyResult(ItemResult.FAILED, "invalid apply result")
        return result

    @staticmethod
    def _final_status(cs: ChangeSet) -> SetStatus:
        if cs.pending_items():
            return SetStatus.OPEN
        results = {i.result for i in cs.items}
        if results == {ItemResult.APPLIED}:
            return SetStatus.COMMITTED
        if ItemResult.APPLIED in results:
            return SetStatus.PARTIALLY_COMMITTED
        return SetStatus.FAILED

    # -- expiry ------------------------------------------------------------

    def expire_due(self) -> int:
        count = self._store.expire_due(self._clock())
        if count:
            self._count("expired")
        return count
