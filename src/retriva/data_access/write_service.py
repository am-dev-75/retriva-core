# SPDX-License-Identifier: Apache-2.0
"""Generic writes: preview and commit of ``data.write_sql`` (Spec 056 §6;
ADR-053).

One execution path serves both steps:

1. connect as ``retriva_agent_writer``; set the data tenant, the write id
   (``app.data_write_item``), the actor and the statement timeout for
   this transaction only;
2. ``SET LOCAL ROLE retriva_agent_data_write`` and run the checked
   statement: the role's column grants and forced RLS bound it (W-2,
   W-3);
3. ``SET LOCAL ROLE retriva_agent_data_derive``: read the rows the
   capture trigger recorded, let the module derive its normalized
   columns, read the captures again;
4. compose one change per row (first ``before``, last ``after``) and
   digest them without the volatile and stamped columns.

``prepare`` then rolls back: nothing persists, the captures included.
``apply`` commits only when the digest equals the one previewed (W-4),
writing the audit row in the same transaction (W-6).
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, \
    Tuple

from retriva.data_access import views as view_catalog
from retriva.data_access import writes as catalog
from retriva.data_access.errors import DataAccessError
from retriva.data_access.service import _json_value, data_tenant
from retriva.data_access.sqlcheck import CheckedWrite, check_write
from retriva.logger import get_logger

_log = get_logger(__name__)

WRITE_PERMISSION = "data:WRITE"
_MAX_PURPOSE = 200
PermissionCheck = Callable[[str, str], bool]


@dataclass(frozen=True)
class WriteLimits:
    statement_timeout_ms: int = 10_000
    max_rows_per_item: int = 200
    max_rows_per_change_set: int = 1_000
    #: Spec 061 R-6: an item changing more rows is sensitive.
    sensitive_rows: int = 50


def sensitivity(changes: List[Dict[str, Any]],
                tables: Dict[str, Any],
                sensitive_rows: int) -> List[str]:
    """Spec 061 R-6: why a write item is sensitive (empty: routine).
    Derived from the prepared rows only, never from the model or the
    request."""
    reasons: List[str] = []
    deleted = sum(1 for c in changes if c["operation"] == "DELETE")
    if deleted:
        reasons.append(f"deletes {deleted} row(s)")
    seen: List[str] = []
    for c in changes:
        table = tables.get(c["table"])
        if table is None:
            continue
        if table.always_sensitive and c["operation"] != "DELETE":
            item = f"changes {table.name}"
            if item not in seen:
                seen.append(item)
            continue
        if c["operation"] != "UPDATE":
            continue
        before, after = c.get("before") or {}, c.get("after") or {}
        for col in table.sensitive_columns:
            if before.get(col) != after.get(col):
                item = f"changes {col} of {table.name}"
                if item not in seen:
                    seen.append(item)
    reasons.extend(seen)
    if len(changes) > sensitive_rows:
        reasons.append(f"changes {len(changes)} rows (more than "
                       f"{sensitive_rows})")
    return reasons


@dataclass
class Execution:
    write_id: str
    checked: CheckedWrite
    tenant: str
    changes: List[Dict[str, Any]]
    digest: str


def _new_write_id() -> str:
    return "w_" + uuid.uuid4().hex


class _DerivedConflict(Exception):
    """A derived-column UPDATE hit a unique index: the row is known."""

    def __init__(self, table: "catalog.WritableTable",
                 row: Dict[str, Any], exc: Exception) -> None:
        super().__init__(str(exc))
        self.table = table
        self.row = row
        self.exc = exc


def _map_write_error(exc: Exception) -> DataAccessError:
    import psycopg2.errors as pgerr
    first = (str(getattr(exc, "pgerror", None) or exc).strip()
             .splitlines() or [""])[0][:300]
    if isinstance(exc, pgerr.UniqueViolation):
        return DataAccessError(
            "UNIQUE_VIOLATION", f"{first} (another row already holds this "
            "value; read it with query_data)")
    if isinstance(exc, pgerr.ForeignKeyViolation):
        return DataAccessError("FOREIGN_KEY_VIOLATION", first)
    if isinstance(exc, (pgerr.CheckViolation, pgerr.NotNullViolation)):
        return DataAccessError("CHECK_VIOLATION", first)
    if isinstance(exc, pgerr.QueryCanceled):
        return DataAccessError(
            "TIMEOUT", "the statement ran longer than the time limit; "
            "narrow its WHERE")
    if isinstance(exc, pgerr.InsufficientPrivilege):
        return DataAccessError(
            "NOT_PERMITTED", f"{first} (only the declared columns of the "
            "writable tables can be written)")
    if isinstance(exc, pgerr.UndefinedColumn):
        return DataAccessError("SYNTAX_ERROR",
                               f"{first} (see describe_data)")
    if isinstance(exc, pgerr.SyntaxError):
        return DataAccessError("SYNTAX_ERROR", first)
    if isinstance(exc, pgerr.RaiseException):
        # A module trigger refused the change (for example an immutable
        # or append-only row).
        return DataAccessError("CHECK_VIOLATION", first)
    return DataAccessError("QUERY_FAILED", first or type(exc).__name__)


def _key_of(table: catalog.WritableTable,
            row: Optional[Mapping[str, Any]]) -> Optional[Tuple]:
    if row is None:
        return None
    return tuple(row.get(k) for k in table.key)


def _only(row: Optional[Mapping[str, Any]],
          columns: set) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    return {k: v for k, v in row.items() if k in columns}


def compose(raw: Sequence[Mapping[str, Any]],
            tables: Mapping[str, catalog.WritableTable]
            ) -> List[Dict[str, Any]]:
    """One change per (table, key): the first ``before`` and the last
    ``after``.  A row inserted then deleted in the same statement
    disappears.  A table with no declaration (a cascade into a table the
    assistant cannot write) is still shown, keyed by its whole row."""
    order: List[Tuple[str, Tuple]] = []
    grouped: Dict[Tuple[str, Tuple], Dict[str, Any]] = {}
    for change in raw:
        name = change["table_name"]
        table = tables.get(name)
        before = change.get("row_before")
        after = change.get("row_after")
        if table is not None:
            # The capture keeps the whole row (audit); the preview and
            # the digest only see the declared columns, the ones the
            # writer may read.
            visible = {c.name for c in table.columns} | set(table.key)
            before = _only(before, visible)
            after = _only(after, visible)
            key = _key_of(table, after if after is not None else before)
        else:
            key = (json.dumps(after if after is not None else before,
                              sort_keys=True, default=str),)
        ident = (name, key)
        current = grouped.get(ident)
        if current is None:
            grouped[ident] = {"table": name, "first_op": change["operation"],
                              "last_op": change["operation"],
                              "before": before, "after": after}
            order.append(ident)
        else:
            current["last_op"] = change["operation"]
            current["after"] = after
    out: List[Dict[str, Any]] = []
    for ident in order:
        g = grouped[ident]
        if g["first_op"] == "INSERT":
            if g["last_op"] == "DELETE":
                continue
            op = "INSERT"
        elif g["last_op"] == "DELETE":
            op = "DELETE"
        else:
            op = "UPDATE"
        out.append({"table": g["table"], "operation": op,
                    "before": g["before"] if op != "INSERT" else None,
                    "after": g["after"] if op != "DELETE" else None})
    return out


def _stable(table: Optional[catalog.WritableTable],
            row: Optional[Mapping[str, Any]], *,
            inserted_columns: Optional[Sequence[str]] = None
            ) -> Optional[Dict[str, Any]]:
    """The part of a row a re-run reproduces.  An inserted row is
    defined by the columns the statement gave and the derived ones
    (defaults such as ``now()``, generated ids and stamps change)."""
    if row is None:
        return None
    if table is None:
        return dict(row)
    if inserted_columns is not None:
        keep = set(inserted_columns) | set(table.derived)
        return {k: v for k, v in row.items() if k in keep}
    drop = set(table.volatile) | set(table.stamped)
    return {k: v for k, v in row.items() if k not in drop}


def digest_changes(changes: Sequence[Mapping[str, Any]],
                   tables: Mapping[str, catalog.WritableTable],
                   statement_columns: Optional[
                       Mapping[str, Sequence[str]]] = None) -> str:
    """SHA-256 over the composed changes without the values a re-run
    changes by itself (generated ids, defaults, timestamps, stamps).
    ``statement_columns`` maps the target table to the columns its
    INSERT named."""
    statement_columns = statement_columns or {}
    material = []
    for c in changes:
        table = tables.get(c["table"])
        inserted = None
        if c["operation"] == "INSERT":
            inserted = tuple(statement_columns.get(c["table"], ()))
        material.append({
            "table": c["table"], "operation": c["operation"],
            "before": _stable(table, c["before"]),
            "after": _stable(table, c["after"],
                             inserted_columns=inserted)})
    material.sort(key=lambda m: json.dumps(m, sort_keys=True, default=str))
    return hashlib.sha256(json.dumps(
        material, sort_keys=True, separators=(",", ":"), default=str
    ).encode()).hexdigest()


def _label_ref(change: Mapping[str, Any], table) -> Tuple[str, Any]:
    """Spec 063 R-1: ('own', value) or ('via', key) or ('', None)."""
    row = (change["before"] if change["operation"] != "INSERT"
           else change["after"]) or {}
    if table is None:
        return "", None
    if table.label_column:
        return "own", row.get(table.label_column)
    if table.label_via:
        return "via", row.get(table.label_via[0])
    return "", None


def row_labels(cur, changes: Sequence[Mapping[str, Any]],
               tables: Mapping[str, catalog.WritableTable]
               ) -> List[Optional[str]]:
    """Spec 063 R-1: a readable name per change, from the values before
    it (a new row: its own values).  A name through another table is
    read in the caller's transaction, under its role and tenant, inside
    a savepoint; any failure leaves the names out.  Never decides
    anything."""
    from psycopg2 import sql as pgsql
    refs = [_label_ref(c, tables.get(c["table"])) for c in changes]
    wanted: Dict[str, set] = {}
    for c, (kind, value) in zip(changes, refs):
        if kind == "via" and value is not None:
            wanted.setdefault(tables[c["table"]].label_via[1], set()).add(
                value)
    found: Dict[Tuple[str, Any], str] = {}
    for target_name, keys in wanted.items():
        target = tables.get(target_name)
        if (target is None or not target.label_column
                or len(target.key) != 1):
            continue
        schema, name = target_name.split(".", 1)
        try:
            cur.execute("SAVEPOINT spec063_labels")
            # The write group reads the declared columns of its tables.
            cur.execute("SET LOCAL ROLE " + catalog.AGENT_DATA_WRITE_ROLE)
            cur.execute(pgsql.SQL("SELECT {k}, {l} FROM {s}.{t} WHERE {k} "
                                  "= ANY(%s)").format(
                k=pgsql.Identifier(target.key[0]),
                l=pgsql.Identifier(target.label_column),
                s=pgsql.Identifier(schema), t=pgsql.Identifier(name)),
                (sorted(keys, key=str),))
            for key, label in cur.fetchall():
                found[(target_name, key)] = label
            cur.execute("RELEASE SAVEPOINT spec063_labels")
        except Exception as exc:  # noqa: BLE001 — names are a convenience
            _log.info("row labels skipped: %s", type(exc).__name__)
            try:
                cur.execute("ROLLBACK TO SAVEPOINT spec063_labels")
            except Exception:  # noqa: BLE001
                pass
    out: List[Optional[str]] = []
    for c, (kind, value) in zip(changes, refs):
        if kind == "own":
            out.append(None if value is None else str(value))
        elif kind == "via" and value is not None:
            label = found.get((tables[c["table"]].label_via[1], value))
            out.append(None if label is None else str(label))
        else:
            out.append(None)
    return out


def _column_kind(table: Optional["catalog.WritableTable"], column: str) -> str:
    """Spec 064 R-1: the declared class of a previewed column, so the
    review page can hide technical fields.  It decides nothing else."""
    if table is None:
        return "other"
    if column in table.key:
        return "key"
    if column in table.insert_columns or column in table.update_columns:
        return "written"
    for kind in ("derived", "stamped", "volatile"):
        if column in getattr(table, kind):
            return kind
    return "other"


def preview_rows(changes: Sequence[Mapping[str, Any]],
                 tables: Mapping[str, catalog.WritableTable],
                 labels: Optional[Sequence[Optional[str]]] = None
                 ) -> List[Dict[str, Any]]:
    """Row-by-row view for the person who commits: the key and, per
    column, before → after (only changed columns for an UPDATE; every
    non-empty column for an INSERT or DELETE).  Volatile columns are
    left out; stamped ones are shown."""
    rows: List[Dict[str, Any]] = []
    # Spec 063 OP-1: a column that an UPDATE changes on some row of the
    # item is shown on every updated row of that table, unchanged ones
    # marked, so the person sees the current value next to the changes.
    changed_somewhere: Dict[str, set] = {}
    for c in changes:
        if c["operation"] == "UPDATE":
            before, after = c["before"] or {}, c["after"] or {}
            changed_somewhere.setdefault(c["table"], set()).update(
                k for k in set(before) | set(after)
                if before.get(k) != after.get(k))
    for index, c in enumerate(changes):
        table = tables.get(c["table"])
        volatile = set(table.volatile) if table else set()
        before = c["before"] or {}
        after = c["after"] or {}
        source = after if c["operation"] != "DELETE" else before
        key = ({k: _json_value(source.get(k)) for k in table.key}
               if table else {})
        cols = []
        for column in sorted(set(before) | set(after)):
            if column in volatile or column == "tenant_id":
                continue
            kind = _column_kind(table, column)
            b, a = before.get(column), after.get(column)
            if c["operation"] == "UPDATE" and b == a:
                if column in changed_somewhere.get(c["table"], ()):
                    cols.append({"column": column, "before": _json_value(b),
                                 "after": _json_value(a), "changed": False,
                                 "kind": kind})
                continue
            if c["operation"] != "UPDATE" and (a if c["operation"] ==
                                               "INSERT" else b) is None:
                continue
            cols.append({"column": column, "before": _json_value(b),
                         "after": _json_value(a), "kind": kind})
        rows.append({"table": c["table"], "operation": c["operation"],
                     "key": key, "columns": cols,
                     # Spec 063 R-1: how the person recognizes the row.
                     "label": (labels[index] if labels is not None
                               and index < len(labels) else None)})
    return rows


class WriteService:
    """Process-wide; stateless apart from configuration."""

    def __init__(self, platform_settings, *, limits: WriteLimits,
                 can: PermissionCheck,
                 pending_rows: Optional[Callable[[str, str], int]] = None,
                 connect: Optional[Callable[[str], Any]] = None) -> None:
        self._settings = platform_settings
        self._limits = limits
        self._can = can
        self._pending_rows = pending_rows
        self._connect_override = connect

    # -- connections and catalog -------------------------------------------

    def _connect(self, role: str):
        if self._connect_override is not None:
            return self._connect_override(role)
        import psycopg2
        return psycopg2.connect(**self._settings.connection_kwargs(role))

    def writer_configured(self) -> bool:
        if self._connect_override is not None:
            return True
        return self._settings.has_password("agent_writer")

    def ensure_validated(self) -> None:
        if catalog.is_validated():
            return
        conn = self._connect("core")
        try:
            invalid = catalog.validate_writable_tables(
                conn, catalog.declared_tables())
        finally:
            conn.close()
        for name, reason in sorted(invalid.items()):
            _log.warning("writable table excluded: table=%s reason=%s",
                         name, reason)
        catalog.set_validation_result(invalid)

    def _tables(self) -> Dict[str, catalog.WritableTable]:
        self.ensure_validated()
        return {t.name: t for t in catalog.valid_tables()}

    def list_tables(self, principal: str) -> List[Dict[str, Any]]:
        if not self._can(principal, WRITE_PERMISSION):
            return []
        return [t.detail() for t in self._tables().values()]

    def status(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"writer_configured": self.writer_configured()}
        try:
            self.ensure_validated()
            out["validated"] = True
        except Exception as exc:  # noqa: BLE001
            out["validated"] = False
            out["error"] = type(exc).__name__
        out["declared_tables"] = len(catalog.declared_tables())
        out["valid_tables"] = len(catalog.valid_tables())
        out["invalid_tables"] = catalog.invalid_tables()
        return out

    # -- the shared execution ------------------------------------------------

    def _check(self, sql_text: str, principal: str) -> CheckedWrite:
        tables = self._tables()
        view_catalog_valid = view_catalog.valid_views()
        if not view_catalog.is_validated():
            from retriva.data_access.service import get_query_service
            try:
                get_query_service().ensure_validated()
            except Exception:  # noqa: BLE001 — views are optional here
                pass
            view_catalog_valid = view_catalog.valid_views()
        permitted = {v.name: v for v in view_catalog_valid
                     if self._can(principal, v.read_permission)}
        refused = {v.name: v for v in view_catalog_valid
                   if v.name not in permitted}
        return check_write(sql_text, writable=tables, permitted=permitted,
                           not_permitted=refused)

    def _tenant(self, checked: CheckedWrite, core_tenant: str) -> str:
        table = self._tables()[checked.table]
        # The module's tenant resolver (as for its views).
        return data_tenant([f"{table.module}.x"] + list(checked.views),
                           core_tenant)

    def _execute(self, cur, checked: CheckedWrite, tenant: str,
                 write_id: str, actor: str) -> Execution:
        from retriva.infrastructure.postgres.tenant import (
            set_tenant_context,
        )
        tables = self._tables()
        set_tenant_context(cur, tenant)
        cur.execute(
            "SELECT set_config('app.data_write_item', %s, true), "
            "set_config('app.data_write_actor', %s, true), "
            "set_config('statement_timeout', %s, true)",
            (write_id, actor[:256],
             str(int(self._limits.statement_timeout_ms))))
        cur.execute("SET LOCAL ROLE " + catalog.AGENT_DATA_WRITE_ROLE)
        cur.execute(checked.sql)
        cur.execute("SET LOCAL ROLE " + catalog.AGENT_DATA_DERIVE_ROLE)
        raw = self._captured(cur, write_id)
        self._derive(cur, compose(raw, tables), tables)
        raw = self._captured(cur, write_id)
        changes = compose(raw, tables)
        return Execution(write_id=write_id, checked=checked, tenant=tenant,
                         changes=changes,
                         digest=digest_changes(
                             changes, tables,
                             {checked.table: checked.columns}))

    @staticmethod
    def _captured(cur, write_id: str) -> List[Dict[str, Any]]:
        cur.execute(
            "SELECT table_name, operation, row_before, row_after "
            "FROM data_access.write_row_changes WHERE write_id = %s "
            "ORDER BY change_seq", (write_id,))
        return [{"table_name": r[0], "operation": r[1],
                 "row_before": r[2], "row_after": r[3]}
                for r in cur.fetchall()]

    @staticmethod
    def _derive(cur, changes: Sequence[Mapping[str, Any]],
                tables: Mapping[str, catalog.WritableTable]) -> None:
        """Replace the derived columns of every inserted or updated row
        with the module's own values (placeholders after an INSERT,
        stale values after an UPDATE of their source)."""
        from psycopg2 import sql as pgsql
        for c in changes:
            table = tables.get(c["table"])
            if table is None or not table.derived or c["after"] is None:
                continue
            wanted = table.derive(c["after"]) or {}
            updates = {k: v for k, v in wanted.items()
                       if k in table.derived and c["after"].get(k) != v}
            if not updates:
                continue
            schema, name = table.name.split(".", 1)
            assignments = pgsql.SQL(", ").join(
                pgsql.SQL("{} = %s").format(pgsql.Identifier(k))
                for k in updates)
            where = pgsql.SQL(" AND ").join(
                pgsql.SQL("{} = %s").format(pgsql.Identifier(k))
                for k in table.key)
            import psycopg2.errors as pgerr
            try:
                cur.execute(pgsql.SQL("UPDATE {}.{} SET {} WHERE {}").format(
                    pgsql.Identifier(schema), pgsql.Identifier(name),
                    assignments, where),
                    list(updates.values())
                    + [c["after"][k] for k in table.key])
            except pgerr.UniqueViolation as exc:
                raise _DerivedConflict(table, {**c["after"], **updates},
                                       exc) from None

    def _full_view_permitted(self, principal: str, name: str) -> bool:
        """Spec 061 R-3: a full-read view under the table's own name that
        this principal may read."""
        try:
            from retriva.data_access import views as view_catalog
            view = next((v for v in view_catalog.valid_views()
                         if v.name == name), None)
        except Exception:  # noqa: BLE001 - the view catalog is optional
            return False
        return view is not None and bool(
            self._can(principal, view.read_permission))

    def _unique_conflict(self, conn, tenant: str, exc: Exception,
                         table: Optional["catalog.WritableTable"],
                         row: Optional[Dict[str, Any]], *,
                         actor: str = "") -> DataAccessError:
        """Spec 060 R-4: an actionable UNIQUE_VIOLATION.  Names the
        constraint and the conflicting key, says whether the row already
        holding it belongs to the same organization (when the proposed
        row is known), and the assistant view to read, if any."""
        diag = getattr(exc, "diag", None)
        constraint = getattr(diag, "constraint_name", None) or ""
        detail = (getattr(diag, "message_detail", None) or "").strip()
        if table is None:
            schema = getattr(diag, "schema_name", None) or ""
            name = getattr(diag, "table_name", None) or ""
            table = self._tables().get(f"{schema}.{name}")
        index = (self._index_of(conn, table, constraint)
                 if row is not None and table is not None and constraint
                 else None)
        if index is not None and not detail:
            # Postgres omits the key when the role lacks SELECT on one of
            # its columns (tenant_id): rebuild it from the known row.
            cols = [c for c in index[0] if c != "tenant_id" and c in row]
            if cols:
                detail = "Key (" + ", ".join(cols) + ")=(" + ", ".join(
                    str(row[c]) for c in cols) + ") already exists."
        conflict: Dict[str, Any] = {"constraint": constraint or None,
                                    "key": detail[:300] or None}
        owner = None
        if index is not None and row.get("organization_id"):
            owner = self._conflict_owner(conn, tenant, table, index, row)
            if owner is not None:
                conflict["existing_row"] = (
                    "SAME_ORGANIZATION"
                    if owner == row.get("organization_id")
                    else "OTHER_ORGANIZATION")
                conflict["organization_id"] = row.get("organization_id")
        view = table.read_view if table is not None else None
        if table is not None and actor and self._full_view_permitted(
                actor, table.name):
            # Spec 061 R-3: a full-rights principal reads the table's
            # own name (the full-read view of the same name).
            view = table.name
        conflict["read_view"] = view
        parts = [f"{constraint or 'a unique index'} refused the change"]
        if detail:
            parts.append(detail[:300])
        if conflict.get("existing_row") == "SAME_ORGANIZATION":
            parts.append(
                f"organization {row.get('organization_id')} already has "
                "this value: nothing to add for it")
        elif conflict.get("existing_row") == "OTHER_ORGANIZATION":
            parts.append(
                "another organization already holds this value (a possible "
                "duplicate or a wrong match)")
        if view:
            parts.append(
                f"read {view} to see which rows already exist, and leave "
                "them out in the statement (WHERE NOT EXISTS (SELECT 1 "
                f"FROM {view} …))")
        else:
            parts.append("the assistant cannot read the existing row")
        return DataAccessError("UNIQUE_VIOLATION", "; ".join(parts) + ".",
                               conflict=conflict)

    @staticmethod
    def _index_of(conn, table: "catalog.WritableTable", constraint: str):
        """(columns, predicate) of a unique index of the table, from the
        system catalog; None when it cannot be read."""
        schema = table.name.split(".", 1)[0]
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT array(SELECT a.attname FROM unnest(i.indkey) k "
                    "JOIN pg_attribute a ON a.attrelid = i.indrelid AND "
                    "a.attnum = k), pg_get_expr(i.indpred, i.indrelid) "
                    "FROM pg_index i JOIN pg_class c ON c.oid = "
                    "i.indexrelid JOIN pg_namespace n ON n.oid = "
                    "c.relnamespace WHERE n.nspname = %s AND c.relname = %s",
                    (schema, constraint))
                found = cur.fetchone()
            conn.rollback()
        except Exception as exc:  # noqa: BLE001 — best effort
            _log.info("unique index lookup skipped: %s", type(exc).__name__)
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            return None
        if not found or not found[0]:
            return None
        return list(found[0]), found[1]

    def _conflict_owner(self, conn, tenant: str,
                        table: "catalog.WritableTable", index,
                        row: Dict[str, Any]) -> Optional[str]:
        """The organization of the row already holding the conflicting
        key, read under the writer role and the tenant policy (the
        failed statement is rolled back).  None when it cannot be told."""
        from psycopg2 import sql as pgsql
        from retriva.infrastructure.postgres.tenant import (
            set_tenant_context,
        )
        schema, name = table.name.split(".", 1)
        columns, predicate = index
        try:
            with conn.cursor() as cur:
                if any(col not in row for col in columns
                       if col != "tenant_id"):
                    return None
                set_tenant_context(cur, tenant)
                cur.execute("SET LOCAL ROLE " + catalog.AGENT_DATA_WRITE_ROLE)
                where = [pgsql.SQL("{} = %s").format(pgsql.Identifier(col))
                         for col in columns if col != "tenant_id"]
                params = [row[col] for col in columns if col != "tenant_id"]
                query = pgsql.SQL("SELECT organization_id FROM {}.{} WHERE "
                                  ).format(pgsql.Identifier(schema),
                                           pgsql.Identifier(name)) \
                    + pgsql.SQL(" AND ").join(where)
                if predicate:
                    # The partial index's own predicate, from the catalog.
                    query += pgsql.SQL(" AND (" + predicate + ")")
                cur.execute(query + pgsql.SQL(" LIMIT 1"), params)
                hit = cur.fetchone()
                return str(hit[0]) if hit else None
        except Exception as exc:  # noqa: BLE001 — best effort, never fails
            _log.info("unique conflict owner lookup skipped: %s",
                      type(exc).__name__)
            return None
        finally:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass

    def _run(self, checked: CheckedWrite, tenant: str, write_id: str,
             actor: str, *, keep: Optional[Callable[[Any, Execution],
                                                    None]] = None,
             inspect: Optional[Callable[[Any, Execution], None]] = None
             ) -> Execution:
        if not self.writer_configured():
            raise DataAccessError("UNAVAILABLE", "generic writes are not "
                                  "configured on this deployment")
        try:
            conn = self._connect("agent_writer")
        except Exception as exc:
            _log.warning("agent writer connection failed: %s",
                         type(exc).__name__)
            raise DataAccessError(
                "UNAVAILABLE", "the data source is not reachable now") \
                from None
        try:
            conn.autocommit = False
            with conn.cursor() as cur:
                try:
                    execution = self._execute(cur, checked, tenant,
                                              write_id, actor)
                    if keep is not None:
                        keep(cur, execution)
                    elif inspect is not None:
                        # A preview reads more before it is rolled back.
                        inspect(cur, execution)
                except DataAccessError:
                    conn.rollback()
                    raise
                except _DerivedConflict as dc:
                    conn.rollback()
                    raise self._unique_conflict(
                        conn, tenant, dc.exc, dc.table, dc.row,
                        actor=actor) from None
                except Exception as exc:
                    conn.rollback()
                    import psycopg2.errors as pgerr
                    if isinstance(exc, pgerr.UniqueViolation):
                        raise self._unique_conflict(
                            conn, tenant, exc, None, None,
                            actor=actor) from None
                    raise _map_write_error(exc) from None
            if keep is None:
                conn.rollback()     # a preview never persists anything
            else:
                conn.commit()
            return execution
        finally:
            conn.close()

    def _bound(self, execution: Execution) -> None:
        count = len(execution.changes)
        if count == 0:
            raise DataAccessError(
                "NO_ROWS_MATCHED", "the statement changes no row; check "
                "the WHERE with query_data")
        if count > self._limits.max_rows_per_item:
            raise DataAccessError(
                "TOO_MANY_ROWS", f"the statement changes {count} rows; at "
                f"most {self._limits.max_rows_per_item} per change — split "
                "it with a narrower WHERE")

    # -- prepare (preview) and apply (commit) --------------------------------

    def preview(self, *, sql: str, purpose: str, core_tenant: str,
                principal: str, session_id: str) -> Dict[str, Any]:
        purpose = (purpose or "").strip()[:_MAX_PURPOSE]
        if not purpose:
            raise DataAccessError("SYNTAX_ERROR", "state the purpose of the "
                                  "change in one line")
        checked = self._check(sql, principal)
        tenant = self._tenant(checked, core_tenant)
        labels: List[Optional[str]] = []

        def read_labels(cur, execution: Execution) -> None:
            labels.extend(row_labels(cur, execution.changes, self._tables()))

        execution = self._run(checked, tenant, _new_write_id(), principal,
                              inspect=read_labels)
        self._bound(execution)
        if self._pending_rows is not None:
            already = int(self._pending_rows(core_tenant, session_id) or 0)
            total = already + len(execution.changes)
            if total > self._limits.max_rows_per_change_set:
                raise DataAccessError(
                    "TOO_MANY_ROWS", f"the pending changes would touch "
                    f"{total} rows; at most "
                    f"{self._limits.max_rows_per_change_set} per change "
                    "set — commit or remove some first")
        tables = self._tables()
        counts: Dict[str, Dict[str, int]] = {}
        for c in execution.changes:
            per = counts.setdefault(c["table"], {"inserted": 0, "updated": 0,
                                                 "deleted": 0})
            per[{"INSERT": "inserted", "UPDATE": "updated",
                 "DELETE": "deleted"}[c["operation"]]] += 1
        warnings: List[str] = []
        for name, table in tables.items():
            mine = [c for c in execution.changes if c["table"] == name]
            if mine and table.warn is not None:
                warnings.extend(table.warn(mine))
        deleted = sum(p["deleted"] for p in counts.values())
        if deleted:
            warnings.append(f"deletes {deleted} row(s); the audit keeps "
                            "their last values")
        return {
            "checked": checked,
            "digest": execution.digest,
            "row_count": len(execution.changes),
            "counts": counts,
            "rows": preview_rows(execution.changes, tables,
                                 labels or None),
            "warnings": warnings,
            "purpose": purpose,
            # Spec 061 R-6: the digest binds these rows, so the commit of
            # the same item has the same class.
            "sensitivity": sensitivity(execution.changes, tables,
                                       self._limits.sensitive_rows),
        }

    def commit(self, *, sql: str, purpose: str, core_tenant: str,
               expected_digest: str, item_id: str, change_set_id: str,
               proposer: str, committer: str, preview_hash: str,
               expect_routine: bool = False
               ) -> Tuple[str, Dict[str, Any]]:
        """Returns ``(outcome, result)`` with outcome ``APPLIED`` or
        ``STALE``; raises :class:`DataAccessError` on a refusal."""
        checked = self._check(sql, committer)
        tenant = self._tenant(checked, core_tenant)
        previous = self._audited(tenant, item_id)
        if previous is not None:
            return "APPLIED", previous
        write_id = _new_write_id()
        stale = {"value": False}

        def keep(cur, execution: Execution) -> None:
            self._bound(execution)
            if execution.digest != expected_digest:
                stale["value"] = True
                raise _Stale()
            if expect_routine and sensitivity(
                    execution.changes, self._tables(),
                    self._limits.sensitive_rows):
                # Spec 061 R-6: confirmed once as routine, now sensitive
                # (the threshold or a declaration changed): not kept.
                stale["value"] = True
                raise _Stale()
            tables = sorted({c["table"] for c in execution.changes})
            cur.execute(
                "INSERT INTO data_access.write_audit (write_id, tenant_id, "
                "item_id, change_set_id, proposer, committer, preview_hash, "
                "sql_text, purpose, tables, row_count, digest) VALUES "
                "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (execution.write_id, tenant, item_id[:64],
                 change_set_id[:64], proposer[:256], committer[:256],
                 preview_hash[:128], (sql or "").strip()[:20000],
                 (purpose or "").strip()[:_MAX_PURPOSE] or "-", tables,
                 len(execution.changes), execution.digest))

        started = time.monotonic()
        try:
            execution = self._run(checked, tenant, write_id, committer,
                                  keep=keep)
        except DataAccessError:
            if stale["value"]:
                return "STALE", {"reason": "the rows changed since the "
                                 "preview; propose the change again"}
            raise
        result = {"write_id": execution.write_id,
                  "row_count": len(execution.changes),
                  "tables": sorted({c["table"] for c in execution.changes}),
                  "sensitivity": sensitivity(execution.changes,
                                             self._tables(),
                                             self._limits.sensitive_rows)}
        _log.info("generic write committed: write_id=%s tables=%s rows=%s "
                  "duration_ms=%s", execution.write_id, result["tables"],
                  result["row_count"],
                  int((time.monotonic() - started) * 1000))
        return "APPLIED", result

    def _audited(self, tenant: str, item_id: str) -> Optional[Dict[str, Any]]:
        """The result of an earlier commit of the same item (apply is
        idempotent on the item id)."""
        from retriva.infrastructure.postgres.tenant import (
            set_tenant_context,
        )
        conn = self._connect("agent_writer")
        try:
            with conn.cursor() as cur:
                set_tenant_context(cur, tenant)
                cur.execute("SET LOCAL ROLE "
                            + catalog.AGENT_DATA_DERIVE_ROLE)
                cur.execute(
                    "SELECT write_id, row_count, tables FROM "
                    "data_access.write_audit WHERE item_id = %s",
                    (item_id,))
                row = cur.fetchone()
            conn.rollback()
        finally:
            conn.close()
        if row is None:
            return None
        return {"write_id": row[0], "row_count": row[1],
                "tables": list(row[2]), "replayed": True}


class _Stale(Exception):
    """Internal: the commit's rows differ from the preview's."""


# -- process singleton ---------------------------------------------------------

_service: Optional[WriteService] = None


def _pending_rows_in_open_set(core_tenant: str, session_id: str) -> int:
    from retriva.change_sets.runtime import get_change_set_service
    try:
        cs = get_change_set_service().current(core_tenant, session_id)
    except Exception:  # noqa: BLE001 — no open set
        return 0
    if cs is None:
        return 0
    return sum(int((i.preview or {}).get("row_count") or 0)
               for i in cs.pending_items()
               if i.operation_id == "data.write_sql")


def get_write_service() -> WriteService:
    global _service
    if _service is None:
        from retriva.change_sets.runtime import default_permissions
        from retriva.change_sets.service import default_role_checker
        from retriva.config import settings
        from retriva.infrastructure.postgres.config import (
            get_platform_settings,
        )
        _service = WriteService(
            get_platform_settings(),
            limits=WriteLimits(
                statement_timeout_ms=settings.data_write_statement_timeout_ms,
                max_rows_per_item=settings.data_write_max_rows_per_item,
                max_rows_per_change_set=(
                    settings.data_write_max_rows_per_change_set),
                sensitive_rows=settings.data_write_sensitive_rows),
            can=default_role_checker(default_permissions(
                settings.change_sets_default_permissions)),
            pending_rows=_pending_rows_in_open_set)
    return _service


def reset_write_service() -> None:
    global _service
    _service = None
