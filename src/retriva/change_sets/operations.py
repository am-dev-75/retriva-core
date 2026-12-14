# SPDX-License-Identifier: Apache-2.0
"""The operation contract every module implements (Spec 052 §5; ADR-051).

An operation is a named change a module can make.  It is declared once
(:class:`OperationDeclaration`) and implemented by two callables:

- ``prepare(args, ctx) -> PreparedChange``: read-only; validates the
  arguments, resolves the target with the declared identity rule, and
  returns the preview and the preconditions.  It MUST write nothing.
  A name-only target raises :class:`TargetAmbiguous`; invalid arguments
  raise :class:`PreparationInvalid`.
- ``apply(item, ctx) -> ApplyResult``: re-checks the committing
  principal's permission and every precondition, applies in one module
  transaction, and is idempotent on ``ctx.item_id``.

The change-set service never calls ``apply`` outside a commit.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple


class Effect(str, Enum):
    STATE_CHANGE = "STATE_CHANGE"
    STAGING = "STAGING"
    PAID_COMPUTE = "PAID_COMPUTE"


class TargetIdentity(str, Enum):
    #: A strong identifier (VAT, registration number, verified domain).
    STRONG_IDENTIFIER = "STRONG_IDENTIFIER"
    #: An opaque id already resolved by a read (an organization id).
    RESOLVED_ID = "RESOLVED_ID"
    #: The operation has no single business target.
    NONE = "NONE"


class Reversibility(str, Enum):
    REVERSIBLE = "REVERSIBLE"
    COMPENSABLE = "COMPENSABLE"
    IRREVERSIBLE = "IRREVERSIBLE"


class ItemResult(str, Enum):
    PENDING = "PENDING"
    APPLIED = "APPLIED"
    STALE = "STALE"
    DENIED = "DENIED"
    FAILED = "FAILED"


OPERATION_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}\.[a-z][a-z0-9_]{0,63}$")
PERMISSION_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}:[A-Z][A-Z0-9_]{0,63}$")
_JSON_TYPES = {"string": str, "integer": int, "number": (int, float),
               "boolean": bool, "array": list, "object": dict}


class DeclarationError(ValueError):
    """An operation declaration breaks the contract."""


class PreparationInvalid(ValueError):
    """The arguments are not valid for this operation."""


class TargetAmbiguous(Exception):
    """The target could not be resolved by the declared identity rule
    (for example a name-only match).  No item is added; the assistant
    asks the user to choose among ``candidates``."""

    def __init__(self, message: str, candidates: List[Dict[str, Any]]):
        super().__init__(message)
        self.candidates = list(candidates)


def _check_params_schema(schema: Mapping[str, Any], operation_id: str) -> None:
    if not isinstance(schema, Mapping) or schema.get("type") != "object":
        raise DeclarationError(f"{operation_id}: params_schema must be an "
                               "object schema")
    if schema.get("additionalProperties") is not False:
        raise DeclarationError(f"{operation_id}: params_schema must be "
                               "closed (additionalProperties: false)")
    props = schema.get("properties")
    if not isinstance(props, Mapping):
        raise DeclarationError(f"{operation_id}: params_schema needs "
                               "properties")
    for name, prop in props.items():
        if not isinstance(prop, Mapping) or prop.get("type") not in _JSON_TYPES:
            raise DeclarationError(f"{operation_id}: property {name!r} needs "
                                   "a JSON type")
    required = schema.get("required", [])
    if not isinstance(required, list) or set(required) - set(props):
        raise DeclarationError(f"{operation_id}: required names unknown "
                               "properties")


@dataclass(frozen=True)
class OperationDeclaration:
    operation_id: str
    effect: Effect
    destructive: bool
    permission: str
    target_identity: TargetIdentity
    reversibility: Reversibility
    params_schema: Mapping[str, Any]
    title: str
    description: str

    def __post_init__(self) -> None:
        oid = self.operation_id
        if not isinstance(oid, str) or not OPERATION_ID_RE.match(oid):
            raise DeclarationError(f"malformed operation_id {oid!r} "
                                   "(<module>.<operation>)")
        try:
            object.__setattr__(self, "effect", Effect(self.effect))
            object.__setattr__(self, "target_identity",
                               TargetIdentity(self.target_identity))
            object.__setattr__(self, "reversibility",
                               Reversibility(self.reversibility))
        except ValueError as exc:
            raise DeclarationError(f"{oid}: {exc}") from exc
        if not isinstance(self.destructive, bool):
            raise DeclarationError(f"{oid}: destructive must be a bool")
        if self.destructive and self.effect is not Effect.STATE_CHANGE:
            raise DeclarationError(f"{oid}: destructive requires "
                                   "STATE_CHANGE")
        if not isinstance(self.permission, str) or not PERMISSION_RE.match(
                self.permission):
            raise DeclarationError(f"{oid}: malformed permission "
                                   f"{self.permission!r} (<module>:<ACTION>)")
        if self.permission.split(":", 1)[0] != oid.split(".", 1)[0]:
            raise DeclarationError(f"{oid}: the permission must belong to "
                                   "the operation's module")
        if not (isinstance(self.title, str) and 0 < len(self.title) <= 120):
            raise DeclarationError(f"{oid}: title must be 1-120 characters")
        if not (isinstance(self.description, str)
                and 0 < len(self.description) <= 1000):
            raise DeclarationError(f"{oid}: description must be 1-1000 "
                                   "characters")
        _check_params_schema(self.params_schema, oid)

    @property
    def module(self) -> str:
        return self.operation_id.split(".", 1)[0]

    def to_public(self) -> Dict[str, Any]:
        """The declaration as the gateway sees it (propose tools)."""
        return {
            "operation_id": self.operation_id, "effect": self.effect.value,
            "destructive": self.destructive, "permission": self.permission,
            "target_identity": self.target_identity.value,
            "reversibility": self.reversibility.value,
            "params_schema": self.params_schema, "title": self.title,
            "description": self.description,
        }

    def validate_args(self, args: Any) -> Dict[str, Any]:
        """Closed-schema check of the proposal arguments (types, unknown
        and required keys); the module validates further in prepare."""
        if not isinstance(args, Mapping):
            raise PreparationInvalid("arguments must be an object")
        props = self.params_schema["properties"]
        unknown = set(args) - set(props)
        if unknown:
            raise PreparationInvalid(f"unknown arguments {sorted(unknown)}")
        missing = set(self.params_schema.get("required", [])) - set(args)
        if missing:
            raise PreparationInvalid(f"missing arguments {sorted(missing)}")
        for name, value in args.items():
            expected = _JSON_TYPES[props[name]["type"]]
            ok = isinstance(value, expected) and not (
                props[name]["type"] in ("integer", "number")
                and isinstance(value, bool))
            if not ok:
                raise PreparationInvalid(f"argument {name!r} must be "
                                         f"{props[name]['type']}")
        return dict(args)


@dataclass(frozen=True)
class PrepareContext:
    tenant_id: str
    principal_id: str
    session_id: str


@dataclass(frozen=True)
class PreparedChange:
    """What ``prepare`` returns.  ``preview`` is shown to the person who
    commits; ``target_label`` names the target in the destructive
    confirmation; ``preconditions`` are opaque state tokens re-checked at
    apply."""

    title: str
    preview: Dict[str, Any]
    preconditions: Dict[str, str] = field(default_factory=dict)
    target_label: Optional[str] = None
    warnings: Tuple[str, ...] = ()
    #: Spec 061 R-6: the item's own class, when the operation decides it
    #: per item (``None``: the declaration's).  A destructive declaration
    #: may mark a routine item ``False``; any item may be marked ``True``.
    destructive: Optional[bool] = None


@dataclass(frozen=True)
class CommitContext:
    tenant_id: str
    change_set_id: str
    item_id: str
    proposer_id: str
    committer_id: str
    preview_hash: str
    has_permission: Callable[[str], bool]


@dataclass(frozen=True)
class ApplyResult:
    outcome: ItemResult
    detail: str = ""
    result: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome", ItemResult(self.outcome))
        if self.outcome is ItemResult.PENDING:
            raise ValueError("apply cannot return PENDING")


@dataclass(frozen=True)
class Operation:
    declaration: OperationDeclaration
    prepare: Callable[[Dict[str, Any], PrepareContext], PreparedChange]
    apply: Callable[[Any, CommitContext], ApplyResult]


class OperationRegistry:
    """The operations of every module, registered once at startup."""

    def __init__(self) -> None:
        self._ops: Dict[str, Operation] = {}
        self._lock = threading.Lock()

    def register(self, operation: Operation) -> None:
        if not isinstance(operation.declaration, OperationDeclaration):
            raise DeclarationError("an operation needs a declaration")
        if not callable(operation.prepare) or not callable(operation.apply):
            raise DeclarationError(f"{operation.declaration.operation_id}: "
                                   "prepare and apply must be callable")
        oid = operation.declaration.operation_id
        with self._lock:
            if oid in self._ops:
                raise DeclarationError(f"{oid}: registered twice")
            self._ops[oid] = operation

    def get(self, operation_id: str) -> Operation:
        try:
            return self._ops[operation_id]
        except KeyError:
            raise KeyError(f"unknown operation {operation_id!r}") from None

    def declarations(self) -> List[OperationDeclaration]:
        return [op.declaration for op in sorted(
            self._ops.values(), key=lambda o: o.declaration.operation_id)]

    def __contains__(self, operation_id: str) -> bool:
        return operation_id in self._ops


_DEFAULT_REGISTRY = OperationRegistry()


def operation_registry() -> OperationRegistry:
    """The process-wide registry modules register into."""
    return _DEFAULT_REGISTRY
