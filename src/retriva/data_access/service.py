# SPDX-License-Identifier: Apache-2.0
"""The read-only query service (Spec 053 §6; ADR-052 decision 1).

Every query:

1. is checked (:mod:`retriva.data_access.sqlcheck`) against the views the
   principal may read;
2. runs as ``retriva_agent_reader`` in a READ ONLY transaction with the
   trusted tenant set by ``SET LOCAL`` and a per-statement timeout;
3. returns at most the row and byte caps (``truncated`` says so); with
   ``save_as`` the result up to the save cap also becomes a CSV session
   attachment with ``origin = DERIVED``;
4. leaves one audit row (SQL text and counters, never values).

The audit row is written for every outcome, success or error; if it
cannot be written the call fails (Constitution §30).
"""

from __future__ import annotations

import csv
import datetime as _dt
import decimal
import io
import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from retriva.data_access import views as catalog
from retriva.data_access.errors import DataAccessError
from retriva.data_access.sqlcheck import check_query
from retriva.data_access.validation import validate_views
from retriva.logger import get_logger

_log = get_logger(__name__)

_SAVE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}\.csv$")
_MAX_PURPOSE = 200
PermissionCheck = Callable[[str, str], bool]


@dataclass(frozen=True)
class QueryLimits:
    statement_timeout_ms: int = 5000
    row_cap: int = 200
    byte_cap: int = 32 * 1024
    save_row_cap: int = 50_000


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") \
            else str(value)
    if isinstance(value, decimal.Decimal):
        return int(value) if value == value.to_integral_value() \
            and abs(value) < 2 ** 53 else float(value)
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    if isinstance(value, _dt.timedelta):
        return value.total_seconds()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(value))} bytes>"
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    return str(value)


def _csv_value(value: Any) -> str:
    v = _json_value(value)
    if v is None:
        return ""
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False, sort_keys=True)
    return str(v)


def data_tenant(views: Sequence[str], core_tenant: str) -> str:
    """The tenant the query's views are read in.  Each module's views
    are read in the tenant its resolver names (the CRM Assistant keys
    its rows by its own tenant); a module without a resolver uses the
    request's Core tenant.  A query whose views resolve to different
    tenants is refused: one statement never spans two tenants."""
    tenants = set()
    for name in views:
        module = name.split(".", 1)[0]
        resolver = catalog.tenant_resolver(module)
        if resolver is None:
            tenants.add(core_tenant)
            continue
        try:
            resolved = (resolver(core_tenant) or "").strip()
        except Exception as exc:
            _log.warning("tenant resolver for %s failed: %s", module,
                         type(exc).__name__)
            resolved = ""
        if not resolved:
            raise DataAccessError(
                "UNAVAILABLE", f"the {module} data is not available on "
                "this deployment now")
        tenants.add(resolved)
    if len(tenants) > 1:
        raise DataAccessError(
            "QUERY_FAILED", "these views belong to separate data scopes "
            "and cannot be combined in one query; query each module's "
            "views separately")
    return tenants.pop() if tenants else core_tenant


def _map_pg_error(exc: Exception) -> DataAccessError:
    """Translate a PostgreSQL error into a typed, model-readable one.
    Only the server's first message line is passed on (it names columns
    or syntax, not row values)."""
    import psycopg2.errors as pgerr
    first = (str(getattr(exc, "pgerror", None) or exc).strip()
             .splitlines() or [""])[0][:300]
    if isinstance(exc, pgerr.QueryCanceled):
        return DataAccessError(
            "TIMEOUT", "the query ran longer than the time limit; "
            "aggregate, filter, or narrow it")
    if isinstance(exc, pgerr.UndefinedColumn):
        return DataAccessError(
            "UNKNOWN_COLUMN", f"{first} (see describe_data for columns)")
    if isinstance(exc, (pgerr.SyntaxError,)):
        return DataAccessError("SYNTAX_ERROR", first)
    if isinstance(exc, (pgerr.InsufficientPrivilege,
                        pgerr.UndefinedTable)):
        return DataAccessError(
            "UNKNOWN_VIEW",
            "the query reads something that is not a catalog view")
    if isinstance(exc, pgerr.ReadOnlySqlTransaction):
        return DataAccessError("NOT_A_SELECT",
                               "queries are read-only")
    return DataAccessError("QUERY_FAILED", first or type(exc).__name__)


class QueryService:
    """One instance per process; stateless apart from configuration."""

    def __init__(self, platform_settings, *, limits: QueryLimits,
                 can: PermissionCheck,
                 save_attachment: Optional[Callable[..., Any]] = None,
                 connect: Optional[Callable[[str], Any]] = None) -> None:
        self._settings = platform_settings
        self._limits = limits
        self._can = can
        self._save_attachment = save_attachment
        self._connect_override = connect

    def has_permission(self, principal: str, permission: str) -> bool:
        """Spec 061 R-5: the Spec 052 role check, for the capabilities
        answer."""
        return bool(self._can(principal, permission))

    # -- connections ---------------------------------------------------------

    def _connect(self, role: str):
        if self._connect_override is not None:
            return self._connect_override(role)
        import psycopg2
        return psycopg2.connect(**self._settings.connection_kwargs(role))

    def reader_configured(self) -> bool:
        if self._connect_override is not None:
            return True
        return self._settings.has_password("agent_reader")

    # -- catalog ---------------------------------------------------------------

    def ensure_validated(self) -> None:
        """Validate declared views once (again after new declarations)."""
        if catalog.is_validated():
            return
        conn = self._connect("core")
        try:
            invalid = validate_views(conn, catalog.declared_views())
        finally:
            conn.close()
        for name, reason in sorted(invalid.items()):
            _log.warning("data view excluded: view=%s reason=%s",
                         name, reason)
        catalog.set_validation_result(invalid)

    def _split(self, principal: str) -> Tuple[Dict[str, Any],
                                               Dict[str, Any]]:
        permitted: Dict[str, Any] = {}
        refused: Dict[str, Any] = {}
        for view in catalog.valid_views():
            if self._can(principal, view.read_permission):
                permitted[view.name] = view
            else:
                refused[view.name] = view
        return permitted, refused

    def list_views(self, principal: str) -> Dict[str, Any]:
        self.ensure_validated()
        permitted, _ = self._split(principal)
        views = [permitted[n] for n in sorted(permitted)]
        return {"catalog_digest": catalog.catalog_digest(views),
                "views": [v.summary() for v in views]}

    def describe_view(self, principal: str, name: str) -> Dict[str, Any]:
        self.ensure_validated()
        permitted, refused = self._split(principal)
        view = permitted.get(name)
        if view is None:
            if name in refused:
                raise DataAccessError("VIEW_NOT_PERMITTED",
                                      f"you may not read the view {name}")
            import difflib
            raise DataAccessError(
                "UNKNOWN_VIEW", f"'{name}' is not a catalog view",
                suggestions=difflib.get_close_matches(
                    name, sorted(permitted), n=3, cutoff=0.5))
        return view.detail()

    def status(self) -> Dict[str, Any]:
        """The readiness view of the capability (spec §11, A-1, A-2)."""
        out: Dict[str, Any] = {"reader_configured": self.reader_configured()}
        try:
            self.ensure_validated()
            out["validated"] = True
        except Exception as exc:
            out["validated"] = False
            out["error"] = type(exc).__name__
        out["declared_views"] = len(catalog.declared_views())
        out["valid_views"] = len(catalog.valid_views())
        out["invalid_views"] = catalog.invalid_views()
        out["catalog_digest"] = catalog.catalog_digest()
        return out

    # -- queries ---------------------------------------------------------------

    def run(self, *, sql: str, tenant_id: str, principal: str,
            session_id: Optional[str] = None,
            correlation_id: Optional[str] = None,
            purpose: Optional[str] = None,
            save_as: Optional[str] = None) -> Dict[str, Any]:
        query_id = "q_" + uuid.uuid4().hex
        started = time.monotonic()
        purpose = (purpose or "").strip()[:_MAX_PURPOSE] or None
        views: Sequence[str] = ()
        try:
            if not self.reader_configured():
                raise DataAccessError(
                    "UNAVAILABLE", "the query capability is not "
                    "configured on this deployment")
            if save_as is not None:
                if not _SAVE_NAME_RE.match(save_as):
                    raise DataAccessError(
                        "INVALID_SAVE_NAME",
                        "save_as must be a file name ending in .csv "
                        "(letters, digits, '.', '_', '-')")
                if not session_id or self._save_attachment is None:
                    raise DataAccessError(
                        "INVALID_SAVE_NAME",
                        "save_as needs a chat session")
            self.ensure_validated()
            permitted, refused = self._split(principal)
            limit = (self._limits.save_row_cap if save_as
                     else self._limits.row_cap) + 1
            checked = check_query(sql, permitted=permitted,
                                  not_permitted=refused, row_limit=limit)
            views = checked.views
            columns, rows = self._execute(
                checked.sql, data_tenant(views, tenant_id))
            result = self._shape(query_id, columns, rows, save_as)
            if save_as:
                saved = self._save(save_as, columns, rows, session_id,
                                   principal, query_id, views)
                result["saved_attachment_id"] = saved
            self._audit(query_id, tenant_id, principal, session_id,
                        correlation_id, sql, views, purpose, "OK",
                        result["row_count"], result["truncated"],
                        result.get("saved_attachment_id"), started)
            return result
        except DataAccessError as err:
            self._audit(query_id, tenant_id, principal, session_id,
                        correlation_id, sql, views, purpose, err.code,
                        None, False, None, started)
            raise

    def _execute(self, sql_text: str, tenant_id: str
                 ) -> Tuple[List[str], List[tuple]]:
        """``tenant_id`` is the data tenant (``data_tenant``), not
        necessarily the request's Core tenant."""
        from retriva.infrastructure.postgres.tenant import (
            set_tenant_context,
        )
        try:
            conn = self._connect("agent_reader")
        except Exception as exc:
            _log.warning("agent reader connection failed: %s",
                         type(exc).__name__)
            raise DataAccessError(
                "UNAVAILABLE", "the data source is not reachable now") \
                from None
        try:
            conn.set_session(readonly=True, autocommit=False)
            with conn.cursor() as cur:
                set_tenant_context(cur, tenant_id)
                cur.execute(
                    "SELECT set_config('statement_timeout', %s, true)",
                    (str(int(self._limits.statement_timeout_ms)),))
                try:
                    cur.execute(sql_text)
                except Exception as exc:
                    conn.rollback()
                    raise _map_pg_error(exc) from None
                columns = [d.name for d in (cur.description or [])]
                rows = cur.fetchall()
            conn.rollback()  # read-only: nothing to keep
            return columns, rows
        finally:
            conn.close()

    def _shape(self, query_id: str, columns: List[str], rows: List[tuple],
               save_as: Optional[str]) -> Dict[str, Any]:
        cap = self._limits.row_cap
        fetched = len(rows)
        overflow = fetched > (self._limits.save_row_cap if save_as
                              else cap)
        out_rows: List[List[Any]] = []
        size = len(json.dumps(columns))
        truncated = overflow or fetched > cap
        for row in rows[:cap]:
            values = [_json_value(v) for v in row]
            size += len(json.dumps(values, ensure_ascii=False)) + 1
            if size > self._limits.byte_cap:
                truncated = True
                break
            out_rows.append(values)
        result: Dict[str, Any] = {
            "query_id": query_id,
            "columns": columns,
            "rows": out_rows,
            "row_count": min(fetched, self._limits.save_row_cap
                             if save_as else cap) if overflow else fetched,
            "truncated": truncated,
        }
        if truncated:
            result["note"] = (
                "the result was cut to fit; aggregate (GROUP BY, COUNT), "
                "filter, or use save_as to keep the full result as a file")
        if overflow:
            result["row_count_is_lower_bound"] = True
        return result

    def _save(self, name: str, columns: List[str], rows: List[tuple],
              session_id: str, principal: str, query_id: str,
              views: Sequence[str]) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(columns)
        for row in rows[:self._limits.save_row_cap]:
            writer.writerow([_csv_value(v) for v in row])
        record = self._save_attachment(
            session_id=session_id, filename=name, media_type="text/csv",
            content=buf.getvalue().encode("utf-8"), owner=principal,
            origin="DERIVED",
            provenance={"kind": "query", "query_id": query_id,
                        "views": list(views), "derived_from": []})
        return record.attachment_id

    def _audit(self, query_id: str, tenant_id: str, principal: str,
               session_id: Optional[str], correlation_id: Optional[str],
               sql_text: str, views: Sequence[str], purpose: Optional[str],
               outcome: str, row_count: Optional[int], truncated: bool,
               saved: Optional[str], started: float) -> None:
        from retriva.infrastructure.postgres.tenant import (
            set_tenant_context,
        )
        duration = int((time.monotonic() - started) * 1000)
        text = (sql_text or "").strip()[:20000] or "<empty>"
        try:
            conn = self._connect("core")
            try:
                with conn:
                    with conn.cursor() as cur:
                        set_tenant_context(cur, tenant_id)
                        cur.execute(
                            "INSERT INTO data_access.query_audit "
                            "(query_id, tenant_id, principal, session_id, "
                            "correlation_id, sql_text, views, purpose, "
                            "outcome, row_count, truncated, "
                            "saved_attachment_id, duration_ms) VALUES "
                            "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                            (query_id, tenant_id, principal[:256],
                             (session_id or None) and session_id[:128],
                             (correlation_id or None)
                             and correlation_id[:128],
                             text, list(views), purpose, outcome,
                             row_count, truncated, saved, duration))
            finally:
                conn.close()
        except DataAccessError:
            raise
        except Exception as exc:
            _log.error("query audit write failed: query_id=%s error=%s",
                       query_id, type(exc).__name__)
            raise DataAccessError(
                "UNAVAILABLE", "the query could not be recorded, so its "
                "result is withheld") from None
        _log.info("data query: id=%s outcome=%s views=%s rows=%s "
                  "duration_ms=%s", query_id, outcome, list(views),
                  row_count, duration)


# -- process singleton ---------------------------------------------------------

_service: Optional[QueryService] = None


def get_query_service() -> QueryService:
    global _service
    if _service is None:
        from retriva.change_sets.runtime import default_permissions
        from retriva.change_sets.service import default_role_checker
        from retriva.config import settings
        from retriva.infrastructure.postgres.config import (
            get_platform_settings,
        )
        from retriva.session.attachments import AttachmentService
        _service = QueryService(
            get_platform_settings(),
            limits=QueryLimits(
                statement_timeout_ms=settings.data_query_statement_timeout_ms,
                row_cap=settings.data_query_row_cap,
                byte_cap=settings.data_query_byte_cap,
                save_row_cap=settings.data_query_save_row_cap),
            can=default_role_checker(default_permissions(
                settings.change_sets_default_permissions)),
            save_attachment=AttachmentService().upload)
    return _service


def reset_query_service() -> None:
    global _service
    _service = None
