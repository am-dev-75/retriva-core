# SPDX-License-Identifier: Apache-2.0
"""Writable-table declarations and their catalog (Spec 056 §5; ADR-053).

A module declares each table the assistant may write generically: the
statements allowed, the columns an INSERT or UPDATE may set, the key,
the columns it derives (with a hook), the columns the operation stamps,
the volatile columns (ids and timestamps a re-run changes) and a
description of every column the model may use.

The declaration is only half of the contract: the module's migration
grants exactly those privileges to ``retriva_agent_data_write`` and
installs the two Core trigger functions on the table.  Start-up
validation (:func:`validate_writable_tables`) checks the database
against the declaration; a mismatch disables the table and is reported
in readiness.  The database grants are the boundary (spec W-2); the
declaration lets Core give clear errors and build the preview.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional, \
    Sequence, Tuple

AGENT_DATA_WRITE_ROLE = "retriva_agent_data_write"
AGENT_DATA_DERIVE_ROLE = "retriva_agent_data_derive"
CAPTURE_FUNCTION = "data_access.capture_row_change"
PREPARE_FUNCTION = "data_access.prepare_written_row"

STATEMENTS = frozenset({"INSERT", "UPDATE", "DELETE"})
_TABLE_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}\.[a-z][a-z0-9_]{0,62}$")
_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_MODULE_RE = re.compile(r"^[a-z][a-z0-9_]{0,30}$")

#: ``derive(after_row) -> {derived column: value}`` (computed by the
#: module's own normalization code, the same one its operations use).
DeriveHook = Callable[[Mapping[str, Any]], Dict[str, Any]]
#: ``warn(changes) -> [message]`` over the composed row changes of one
#: table (no database access).
WarnHook = Callable[[Sequence[Mapping[str, Any]]], List[str]]


@dataclass(frozen=True)
class WritableColumn:
    name: str
    type: str
    description: str


@dataclass(frozen=True)
class WritableTable:
    name: str
    module: str
    description: str
    key: Tuple[str, ...]
    statements: FrozenSet[str]
    columns: Tuple[WritableColumn, ...]
    insert_columns: Tuple[str, ...] = ()
    update_columns: Tuple[str, ...] = ()
    derived: Tuple[str, ...] = ()
    stamped: Tuple[str, ...] = ()
    volatile: Tuple[str, ...] = ()
    derive: Optional[DeriveHook] = field(default=None, compare=False)
    warn: Optional[WarnHook] = field(default=None, compare=False)
    version: int = 1
    #: Spec 060 R-4: the assistant view that reads this table, if any
    #: (for example ``crm.organization_domains``); named in a conflict.
    read_view: Optional[str] = None
    #: Spec 061 R-6: changing one of these columns makes a write item
    #: sensitive (for example the legal name, country, status).
    sensitive_columns: Tuple[str, ...] = ()
    #: Spec 061 R-6: every change of this table is sensitive (for example
    #: identifiers).
    always_sensitive: bool = False
    #: Spec 063 R-1: how a changed row is named for the person.  Either a
    #: column of this table (``label_column``, e.g. the legal name), or a
    #: column holding the key of another writable table whose own
    #: ``label_column`` names it (``label_via = (column, table)``).
    label_column: Optional[str] = None
    label_via: Optional[Tuple[str, str]] = None

    def __post_init__(self) -> None:
        if not _TABLE_RE.match(self.name):
            raise ValueError(f"invalid writable table {self.name!r} "
                             "(expected '<schema>.<table>')")
        if self.name.split(".", 1)[0].startswith(("views_", "pg_")) or \
                self.name.split(".", 1)[0] in ("information_schema",
                                               "data_access"):
            raise ValueError(f"{self.name}: not a business table")
        if not _MODULE_RE.match(self.module):
            raise ValueError(f"{self.name}: invalid module {self.module!r}")
        if not self.description.strip():
            raise ValueError(f"{self.name}: description required")
        statements = frozenset(self.statements)
        object.__setattr__(self, "statements", statements)
        if not statements or statements - STATEMENTS:
            raise ValueError(f"{self.name}: statements must be a subset of "
                             f"{sorted(STATEMENTS)}")
        names = [c.name for c in self.columns]
        if len(set(names)) != len(names):
            raise ValueError(f"{self.name}: duplicate column names")
        for col in self.columns:
            if not _IDENT_RE.match(col.name):
                raise ValueError(f"{self.name}: invalid column {col.name!r}")
            if not col.description.strip():
                raise ValueError(f"{self.name}: column {col.name} needs a "
                                 "description")
        known = set(names)
        for label, group in (("key", self.key),
                             ("insert_columns", self.insert_columns),
                             ("update_columns", self.update_columns),
                             ("derived", self.derived),
                             ("stamped", self.stamped),
                             ("volatile", self.volatile)):
            unknown = set(group) - known
            if unknown:
                raise ValueError(f"{self.name}: {label} not among the "
                                 f"columns: {sorted(unknown)}")
        if not self.key:
            raise ValueError(f"{self.name}: a key is required")
        if ("INSERT" in statements) != bool(self.insert_columns):
            raise ValueError(f"{self.name}: insert_columns go with INSERT")
        if ("UPDATE" in statements) != bool(self.update_columns):
            raise ValueError(f"{self.name}: update_columns go with UPDATE")
        writable = set(self.insert_columns) | set(self.update_columns)
        clash = writable & (set(self.derived) | set(self.stamped)
                            | set(self.volatile) | set(self.key))
        if clash:
            raise ValueError(f"{self.name}: the statement may not set "
                             f"derived, stamped, volatile or key columns: "
                             f"{sorted(clash)}")
        if self.derived and self.derive is None:
            raise ValueError(f"{self.name}: derived columns need a hook")
        if self.version < 1:
            raise ValueError(f"{self.name}: version must be >= 1")
        if self.read_view is not None and not _TABLE_RE.match(
                self.read_view):
            raise ValueError(f"{self.name}: invalid read_view "
                             f"{self.read_view!r}")
        unknown = set(self.sensitive_columns) - set(names)
        if unknown:
            raise ValueError(f"{self.name}: sensitive columns not among "
                             f"columns: {sorted(unknown)}")
        if self.label_column is not None and self.label_column not in known:
            raise ValueError(f"{self.name}: label_column not among the "
                             f"columns: {self.label_column!r}")
        if self.label_via is not None:
            if (len(self.label_via) != 2
                    or self.label_via[0] not in known
                    or not _TABLE_RE.match(str(self.label_via[1]))):
                raise ValueError(f"{self.name}: label_via must be (one of "
                                 "the columns, '<schema>.<table>')")

    @property
    def filter_columns(self) -> Tuple[str, ...]:
        """The columns the write group may read (a WHERE, SET or
        INSERT … SELECT may use them): every declared column."""
        return tuple(c.name for c in self.columns)

    def summary(self) -> Dict[str, Any]:
        return {"name": self.name, "description": self.description,
                "statements": sorted(self.statements)}

    def detail(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "statements": sorted(self.statements),
            "key": list(self.key),
            "columns": [{"name": c.name, "type": c.type,
                         "description": c.description}
                        for c in self.columns],
            "insert_columns": list(self.insert_columns),
            "update_columns": list(self.update_columns),
            "set_by_retriva": sorted(set(self.derived) | set(self.stamped)
                                     | set(self.volatile)
                                     | (set(self.key)
                                        if "INSERT" in self.statements
                                        else set())),
            "version": self.version,
        }


@dataclass
class _Catalog:
    declared: Dict[str, WritableTable] = field(default_factory=dict)
    invalid: Dict[str, str] = field(default_factory=dict)
    validated: bool = False


_lock = threading.Lock()
_catalog = _Catalog()


def register_writable_table(table: WritableTable) -> bool:
    with _lock:
        current = _catalog.declared.get(table.name)
        if current is not None:
            if current != table:
                raise ValueError(f"writable table {table.name} already "
                                 "registered with a different declaration")
            return False
        _catalog.declared[table.name] = table
        _catalog.validated = False
        return True


def register_writable_tables(tables: Sequence[WritableTable]) -> int:
    return sum(1 for t in tables if register_writable_table(t))


def declared_tables() -> List[WritableTable]:
    with _lock:
        return [_catalog.declared[n] for n in sorted(_catalog.declared)]


def set_validation_result(invalid: Dict[str, str]) -> None:
    with _lock:
        _catalog.invalid = dict(invalid)
        _catalog.validated = True


def is_validated() -> bool:
    with _lock:
        return _catalog.validated


def invalid_tables() -> Dict[str, str]:
    with _lock:
        return dict(_catalog.invalid)


def valid_tables() -> List[WritableTable]:
    """Declared tables that passed validation (none before: fail
    closed)."""
    with _lock:
        if not _catalog.validated:
            return []
        return [_catalog.declared[n] for n in sorted(_catalog.declared)
                if n not in _catalog.invalid]


def catalog_digest(tables: Optional[Sequence[WritableTable]] = None) -> str:
    items = tables if tables is not None else valid_tables()
    material = [{"name": t.name, "version": t.version,
                 "statements": sorted(t.statements),
                 "insert": list(t.insert_columns),
                 "update": list(t.update_columns)}
                for t in sorted(items, key=lambda t: t.name)]
    return hashlib.sha256(json.dumps(
        material, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def reset_writable_catalog_for_tests() -> None:
    with _lock:
        _catalog.declared.clear()
        _catalog.invalid.clear()
        _catalog.validated = False


# -- validation against PostgreSQL -------------------------------------------

def _column_privileges(cur, role: str, oid: int,
                       columns: Sequence[str], privilege: str) -> set:
    held = set()
    for column in columns:
        cur.execute("SELECT has_column_privilege(%s, %s::oid, %s, %s)",
                    (role, oid, column, privilege))
        if cur.fetchone()[0]:
            held.add(column)
    return held


def _function_oid(cur, qualified: str) -> Optional[int]:
    schema, name = qualified.split(".", 1)
    cur.execute(
        "SELECT p.oid FROM pg_proc p JOIN pg_namespace n "
        "ON n.oid = p.pronamespace WHERE n.nspname = %s AND p.proname = %s "
        "AND p.pronargs = 0", (schema, name))
    row = cur.fetchone()
    return row[0] if row else None


def _has_trigger(cur, oid: int, function: str, *, before: bool,
                 events: Sequence[str]) -> bool:
    """A row-level trigger calling ``function``, enabled, with the
    timing and at least the given events."""
    function_oid = _function_oid(cur, function)
    if function_oid is None:
        return False
    cur.execute(
        "SELECT t.tgtype FROM pg_trigger t WHERE t.tgrelid = %s "
        "AND NOT t.tgisinternal AND t.tgenabled <> 'D' AND t.tgfoid = %s",
        (oid, function_oid))
    for (tgtype,) in cur.fetchall():
        row = bool(tgtype & 1)
        is_before = bool(tgtype & 2)
        flags = {"INSERT": bool(tgtype & 4), "DELETE": bool(tgtype & 8),
                 "UPDATE": bool(tgtype & 16)}
        if row and is_before == before and all(flags[e] for e in events):
            return True
    return False


def _reason_for(cur, table: WritableTable) -> str:
    schema, name = table.name.split(".", 1)
    cur.execute(
        "SELECT c.oid, c.relkind, c.relrowsecurity, c.relforcerowsecurity "
        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = %s AND c.relname = %s", (schema, name))
    found = cur.fetchone()
    if found is None:
        return f"{table.name} does not exist"
    oid, kind, rls, forced = found
    if kind not in ("r", "p"):
        return f"{table.name} is not a table"
    if not (rls and forced):
        return "row-level security is not forced"
    cur.execute(
        "SELECT attname FROM pg_attribute WHERE attrelid = %s "
        "AND attnum > 0 AND NOT attisdropped", (oid,))
    actual = [r[0] for r in cur.fetchall()]
    missing = sorted({c.name for c in table.columns} - set(actual))
    if missing:
        return f"declared columns missing: {missing}"
    role = AGENT_DATA_WRITE_ROLE
    expected = {
        "INSERT": set(table.insert_columns),
        "UPDATE": set(table.update_columns),
        "SELECT": set(table.filter_columns),
    }
    for privilege, want in expected.items():
        held = _column_privileges(cur, role, oid, actual, privilege)
        if held != want:
            extra = sorted(held - want)
            lacking = sorted(want - held)
            return (f"{role} {privilege} grants differ from the declaration"
                    f" (extra: {extra}; missing: {lacking})")
    cur.execute("SELECT has_table_privilege(%s, %s::oid, 'DELETE'), "
                "has_table_privilege(%s, %s::oid, 'TRUNCATE'), "
                "has_table_privilege(%s, %s::oid, 'TRIGGER'), "
                "has_table_privilege(%s, %s::oid, 'REFERENCES')",
                (role, oid) * 4)
    can_delete, can_truncate, can_trigger, can_reference = cur.fetchone()
    if can_delete != ("DELETE" in table.statements):
        return f"{role} DELETE grant differs from the declaration"
    if can_truncate or can_trigger or can_reference:
        return f"{role} holds TRUNCATE, TRIGGER or REFERENCES"
    derive = AGENT_DATA_DERIVE_ROLE
    held = _column_privileges(cur, derive, oid, actual, "UPDATE")
    if held != set(table.derived):
        return (f"{derive} UPDATE grants must be exactly the derived "
                f"columns {sorted(table.derived)}, found {sorted(held)}")
    held = _column_privileges(cur, derive, oid, actual, "INSERT")
    cur.execute("SELECT has_table_privilege(%s, %s::oid, 'DELETE')",
                (derive, oid))
    if held or cur.fetchone()[0]:
        return f"{derive} may only update derived columns"
    if not _has_trigger(cur, oid, CAPTURE_FUNCTION, before=False,
                        events=("INSERT", "UPDATE", "DELETE")):
        return "the capture trigger (AFTER INSERT OR UPDATE OR DELETE, " \
               "FOR EACH ROW) is missing"
    if not _has_trigger(cur, oid, PREPARE_FUNCTION, before=True,
                        events=("INSERT", "UPDATE")):
        return "the prepare trigger (BEFORE INSERT OR UPDATE, FOR EACH " \
               "ROW) is missing"
    return ""


def validate_writable_tables(conn, tables: Sequence[WritableTable]
                             ) -> Dict[str, str]:
    """``{table: reason}`` for every declared table that is NOT valid.
    Read-only (system catalogs and privilege functions)."""
    invalid: Dict[str, str] = {}
    with conn.cursor() as cur:
        for table in tables:
            try:
                reason = _reason_for(cur, table)
            except Exception as exc:  # noqa: BLE001 — exclude the table
                conn.rollback()
                reason = f"validation failed: {type(exc).__name__}"
            if reason:
                invalid[table.name] = reason
    conn.rollback()
    return invalid
