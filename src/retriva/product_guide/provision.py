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
"""Placing a product-guide edition in tenant collections (Spec 051 §9).

All store access goes through :class:`Ports`, so the planning and apply
logic is tested with fakes and the real adapters stay thin.

Per collection, ``apply``:
1. creates the system KB if absent;
2. skips the collection when its ``edition_digest`` already matches;
3. submits every page through Core's durable ingestion pipeline under a
   stable logical reference, so a changed page becomes a new version of
   the same document (Spec 028), and waits for the jobs;
4. deletes the pages that are no longer in the edition (§28);
5. writes ``guide_version`` and ``edition_digest`` last (commit marker).

A failure leaves the previous edition serving and the marker unchanged;
a rerun resumes.  Every outcome writes one content-free evidence record.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Dict, Iterable, List, Optional, Sequence

from retriva.domain.kb import SYSTEM_KB_ID, SYSTEM_KB_NAME
from retriva.product_guide.edition import BuiltPage, Edition

CREATE = "create"
UPDATE = "update"
UNCHANGED = "unchanged"
BLOCKED = "blocked"

SUCCEEDED = "succeeded"


@dataclass
class KbState:
    """What the operator command needs to know about the system KB."""

    exists: bool
    is_system: bool = False
    guide_version: Optional[str] = None
    edition_digest: Optional[str] = None


@dataclass
class Ports:
    list_collections: Callable[[], List[str]]
    kb_state: Callable[[str], KbState]
    #: True when another KB of the collection already uses the reserved name.
    name_taken: Callable[[str], bool]
    create_kb: Callable[[str], None]
    set_markers: Callable[[str, str, str], None]
    delete_kb: Callable[[str], None]
    stage_page: Callable[[str, BuiltPage], str]
    submit_page: Callable[[str, str, BuiltPage, str], str]
    wait_jobs: Callable[[str, Sequence[str]], Dict[str, str]]
    present_pages: Callable[[str], set]
    delete_page: Callable[[str, str], None]
    write_evidence: Callable[[dict], None]


@dataclass
class CollectionResult:
    collection: str
    action: str
    outcome: str = ""
    created: int = 0
    updated: int = 0
    deleted: int = 0
    unchanged: int = 0
    detail: str = ""


@dataclass
class RunReport:
    run_id: str
    results: List[CollectionResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(r.outcome in (SUCCEEDED, UNCHANGED, "planned")
                   for r in self.results)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def resolve_collections(ports: Ports, collections: Sequence[str],
                        all_known: bool) -> List[str]:
    chosen = set(collections)
    if all_known:
        chosen |= set(ports.list_collections())
    if not chosen:
        raise ValueError("no collection selected: pass --collection or "
                         "--all-known")
    return sorted(chosen)


def plan_collection(ports: Ports, collection: str,
                    edition: Optional[Edition]) -> str:
    state = ports.kb_state(collection)
    if not state.exists:
        return BLOCKED if ports.name_taken(collection) else CREATE
    if not state.is_system:
        return BLOCKED
    if edition is not None and state.edition_digest == edition.digest:
        return UNCHANGED
    return UPDATE


def plan(ports: Ports, edition: Edition, collections: Sequence[str],
         *, all_known: bool = False) -> RunReport:
    report = RunReport(run_id=uuid.uuid4().hex)
    for collection in resolve_collections(ports, collections, all_known):
        action = plan_collection(ports, collection, edition)
        report.results.append(CollectionResult(collection, action,
                                               outcome="planned"))
    return report


def _evidence(ports: Ports, run_id: str, operator: str, subcommand: str,
              result: CollectionResult, before: KbState,
              edition: Optional[Edition]) -> None:
    ports.write_evidence({
        "run_id": run_id, "at": _now(), "operator": operator,
        "subcommand": subcommand, "collection": result.collection,
        "kb_id": SYSTEM_KB_ID, "action": result.action,
        "outcome": result.outcome,
        "previous_guide_version": before.guide_version,
        "previous_edition_digest": before.edition_digest,
        "guide_version": edition.guide_version if edition else None,
        "edition_digest": edition.digest if edition else None,
        "pages_created": result.created, "pages_updated": result.updated,
        "pages_deleted": result.deleted,
        "pages_unchanged": result.unchanged,
        "detail": result.detail,
    })


def apply(ports: Ports, edition: Edition, collections: Sequence[str], *,
          operator: str, tenant_id: str,
          all_known: bool = False) -> RunReport:
    if not operator:
        raise ValueError("--operator is required")
    report = RunReport(run_id=uuid.uuid4().hex)
    for collection in resolve_collections(ports, collections, all_known):
        before = ports.kb_state(collection)
        action = plan_collection(ports, collection, edition)
        result = CollectionResult(collection, action)
        try:
            _apply_one(ports, edition, collection, tenant_id, before,
                       action, result)
        except Exception as exc:  # noqa: BLE001 — recorded, run continues
            result.outcome = "failed"
            result.detail = f"error:{type(exc).__name__}"
        report.results.append(result)
        _evidence(ports, report.run_id, operator, "apply", result, before,
                  edition)
    return report


def _apply_one(ports: Ports, edition: Edition, collection: str,
               tenant_id: str, before: KbState, action: str,
               result: CollectionResult) -> None:
    if action == BLOCKED:
        result.outcome = BLOCKED
        result.detail = ("reserved name used by another KB"
                         if not before.exists
                         else "reserved id used by a non-system KB")
        return
    if action == UNCHANGED:
        result.outcome = UNCHANGED
        result.unchanged = len(edition.pages)
        return
    if action == CREATE:
        ports.create_kb(collection)
    present = set(ports.present_pages(collection))
    jobs: Dict[str, str] = {}
    for page in edition.pages:
        source_uri = ports.stage_page(edition.digest, page)
        jobs[ports.submit_page(collection, tenant_id, page, source_uri)] = \
            page.ref
    statuses = ports.wait_jobs(tenant_id, list(jobs))
    failed = sorted(ref for job, ref in jobs.items()
                    if statuses.get(job) != SUCCEEDED)
    if failed:
        # The commit marker stays on the previous edition: a rerun resumes.
        result.outcome = "failed"
        result.detail = f"pages_failed:{len(failed)}"
        return
    wanted = {page.ref for page in edition.pages}
    for ref in sorted(present - wanted):
        ports.delete_page(collection, ref)
        result.deleted += 1
    result.created = len(wanted - present)
    result.updated = len(wanted & present)
    ports.set_markers(collection, edition.guide_version, edition.digest)
    result.outcome = SUCCEEDED


def status(ports: Ports, collections: Sequence[str], *,
           all_known: bool = False,
           edition: Optional[Edition] = None) -> List[dict]:
    rows = []
    for collection in resolve_collections(ports, collections, all_known):
        state = ports.kb_state(collection)
        rows.append({
            "collection": collection, "present": state.exists,
            "system": state.is_system,
            "guide_version": state.guide_version,
            "edition_digest": state.edition_digest,
            "matches": (None if edition is None
                        else state.edition_digest == edition.digest),
        })
    return rows


def remove(ports: Ports, collections: Sequence[str], *, operator: str,
           all_known: bool = False) -> RunReport:
    if not operator:
        raise ValueError("--operator is required")
    report = RunReport(run_id=uuid.uuid4().hex)
    for collection in resolve_collections(ports, collections, all_known):
        before = ports.kb_state(collection)
        result = CollectionResult(collection, "remove")
        if not before.exists:
            result.outcome = UNCHANGED
        elif not before.is_system:
            result.outcome = BLOCKED
            result.detail = "reserved id used by a non-system KB"
        else:
            try:
                ports.delete_kb(collection)
                result.outcome = SUCCEEDED
            except Exception as exc:  # noqa: BLE001
                result.outcome = "failed"
                result.detail = f"error:{type(exc).__name__}"
        report.results.append(result)
        _evidence(ports, report.run_id, operator, "remove", result, before,
                  None)
    return report


__all__ = ["Ports", "KbState", "RunReport", "CollectionResult", "plan",
           "apply", "status", "remove", "CREATE", "UPDATE", "UNCHANGED",
           "BLOCKED", "SYSTEM_KB_NAME"]
