# SPDX-License-Identifier: Apache-2.0
"""The declared operation ``data.write_sql`` (Spec 056 §6.1; ADR-053
decision 1).

Registered only when ``DATA_WRITE_ENABLED`` is on (W-8).  ``prepare``
previews the exact rows in a rolled-back transaction; ``apply`` runs
the statement again and commits only when the same rows change the
same way.  The gateway turns the declaration into the
``propose_data__write_sql`` tool; nothing here is reachable otherwise.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from retriva.change_sets.operations import (
    ApplyResult,
    CommitContext,
    Effect,
    ItemResult,
    Operation,
    OperationDeclaration,
    OperationRegistry,
    PrepareContext,
    PreparationInvalid,
    PreparedChange,
    Reversibility,
    TargetIdentity,
    operation_registry,
)
from retriva.data_access.errors import DataAccessError
from retriva.data_access.write_service import (
    WRITE_PERMISSION,
    WriteService,
    get_write_service,
)

OPERATION_ID = "data.write_sql"

DECLARATION = OperationDeclaration(
    operation_id=OPERATION_ID,
    effect=Effect.STATE_CHANGE,
    destructive=True,
    permission=WRITE_PERMISSION,
    target_identity=TargetIdentity.RESOLVED_ID,
    reversibility=Reversibility.COMPENSABLE,
    params_schema={
        "type": "object",
        "properties": {
            "sql": {"type": "string",
                    "description": "One INSERT, UPDATE or DELETE on a "
                                   "writable table (see describe_data). "
                                   "Name the rows by their keys, found "
                                   "first with query_data."},
            "purpose": {"type": "string",
                        "description": "One line: why the change is made "
                                       "(shown in the preview and kept in "
                                       "the audit)."},
        },
        "required": ["sql", "purpose"],
        "additionalProperties": False,
    },
    title="Change data rows",
    description=(
        "Last resort for a data correction no other proposal covers: one "
        "INSERT, UPDATE or DELETE on a writable table. Retriva runs it "
        "without saving and shows every row it would change, before and "
        "after; a person commits those exact rows in the pending-changes "
        "panel. Ids, tenant, normalized and provenance columns are set by "
        "Retriva. Prefer a specific proposal when one exists."),
)


def _service_or(service: Optional[WriteService]) -> WriteService:
    return service if service is not None else get_write_service()


def _invalid(err: DataAccessError) -> PreparationInvalid:
    message = f"{err.code}: {err.message}"
    if err.suggestions:
        message += f" (see: {', '.join(err.suggestions[:5])})"
    return PreparationInvalid(message)


def build_operation(service: Optional[WriteService] = None) -> Operation:
    def prepare(args: Dict[str, Any], ctx: PrepareContext) -> PreparedChange:
        svc = _service_or(service)
        try:
            out = svc.preview(sql=args["sql"], purpose=args["purpose"],
                              core_tenant=ctx.tenant_id,
                              principal=ctx.principal_id,
                              session_id=ctx.session_id)
        except DataAccessError as err:
            raise _invalid(err) from None
        checked = out["checked"]
        reasons = list(out.get("sensitivity") or [])
        main = out["counts"].get(checked.table) or {}
        main_rows = sum(main.values()) or out["row_count"]
        label = f"{main_rows} rows in {checked.table}"
        return PreparedChange(
            title=f"{checked.statement} on {checked.table}: "
                  f"{out['purpose']}"[:120],
            preview={
                "kind": "data_rows",
                "purpose": out["purpose"],
                "statement": checked.statement,
                "table": checked.table,
                "sql": args["sql"].strip(),
                "row_count": out["row_count"],
                "counts": out["counts"],
                "rows": out["rows"],
                # Spec 061 R-6: routine items commit with the panel's one
                # confirmation; sensitive ones ask again, with reasons.
                "sensitivity": {
                    "class": "SENSITIVE" if reasons else "ROUTINE",
                    "reasons": reasons},
            },
            preconditions={"digest": out["digest"]},
            target_label=label,
            warnings=tuple(out["warnings"]),
            destructive=bool(reasons),
        )

    def apply(item: Any, ctx: CommitContext) -> ApplyResult:
        if not ctx.has_permission(WRITE_PERMISSION):
            return ApplyResult(ItemResult.DENIED,
                               f"missing permission {WRITE_PERMISSION}")
        svc = _service_or(service)
        args = dict(item.args)
        try:
            outcome, result = svc.commit(
                sql=args["sql"], purpose=args["purpose"],
                core_tenant=ctx.tenant_id,
                expected_digest=item.preconditions.get("digest", ""),
                item_id=ctx.item_id, change_set_id=ctx.change_set_id,
                proposer=ctx.proposer_id, committer=ctx.committer_id,
                preview_hash=ctx.preview_hash,
                # Spec 061 R-6: a routine item is committed only while it
                # is still routine (re-derived before anything is kept).
                expect_routine=not getattr(item, "destructive", True))
        except DataAccessError as err:
            return ApplyResult(ItemResult.FAILED, err.code,
                               {"message": err.message[:300]})
        if outcome == "STALE":
            return ApplyResult(ItemResult.STALE, "rows changed since the "
                               "preview", result)
        return ApplyResult(ItemResult.APPLIED, "", result)

    return Operation(declaration=DECLARATION, prepare=prepare, apply=apply)


def register_write_operation(registry: Optional[OperationRegistry] = None,
                             service: Optional[WriteService] = None) -> bool:
    """Register ``data.write_sql`` once.  Returns True when added."""
    registry = registry if registry is not None else operation_registry()
    if OPERATION_ID in registry:
        return False
    registry.register(build_operation(service))
    return True
