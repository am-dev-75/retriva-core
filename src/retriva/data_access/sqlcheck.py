# SPDX-License-Identifier: Apache-2.0
"""Checks a model-written query before it runs (Spec 053 §6.2).

These checks exist to give the model clear, actionable errors.  They are
NOT the security boundary: PostgreSQL is (a read-only transaction, a
reader role with no table privilege, owner-rights views over FORCE RLS
tables; spec I-1 to I-3).  A query that slipped past these checks would
still be refused by the database.

The one check that also protects the tenant boundary is the function
allow-list: ``set_config`` inside a query could otherwise rewrite
``app.current_tenant`` mid-statement, so functions not known to be safe
are refused by name.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Dict, List, Mapping, Tuple

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from retriva.data_access.errors import DataAccessError
from retriva.data_access.views import ViewDeclaration

MAX_SQL_CHARS = 20_000

#: Statement or clause types that never belong in a read-only query.
_FORBIDDEN_NODE_NAMES = (
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter",
    "AlterTable", "Command", "TruncateTable", "Copy", "Into", "Lock",
    "Set", "Transaction", "Commit", "Rollback", "Grant", "Revoke", "Use",
    "Pragma", "LoadData", "Analyze", "Execute", "Declare", "Refresh",
)
_FORBIDDEN_NODES: Tuple[type, ...] = tuple(
    getattr(exp, n) for n in _FORBIDDEN_NODE_NAMES if hasattr(exp, n))

#: Root types a query may have.
_ROOT_TYPES: Tuple[type, ...] = tuple(
    getattr(exp, n) for n in ("Select", "Union", "Intersect", "Except",
                              "SetOperation", "Subquery")
    if hasattr(exp, n))

#: PostgreSQL functions sqlglot does not model (it parses them as
#: ``Anonymous``) that are safe in a read-only analytic query.  Every
#: other anonymous function is refused.  Functions sqlglot models
#: natively (COUNT, LOWER, COALESCE, STRING_AGG, DATE_TRUNC, …) are
#: standard SQL and allowed unless listed in ``_DENIED``.
_ALLOWED_ANONYMOUS = frozenset({
    # strings
    "initcap", "btrim", "ltrim", "rtrim", "lpad", "rpad", "translate",
    "char_length", "character_length", "octet_length", "strpos",
    "position", "left", "right", "reverse", "repeat", "replace",
    "concat_ws", "format", "split_part", "starts_with", "md5",
    "regexp_match", "regexp_matches", "regexp_split_to_array",
    "regexp_split_to_table", "regexp_count", "regexp_instr",
    "regexp_substr", "string_to_array", "array_to_string", "quote_ident",
    "quote_literal", "unaccent", "normalize",
    # arrays and JSON
    "array_length", "array_position", "array_positions", "array_remove",
    "array_cat", "array_append", "array_prepend", "cardinality",
    "unnest", "jsonb_extract_path_text", "json_extract_path_text",
    "jsonb_extract_path", "json_extract_path", "jsonb_array_length",
    "json_array_length", "jsonb_array_elements", "json_array_elements",
    "jsonb_array_elements_text", "json_array_elements_text",
    "jsonb_object_keys", "json_object_keys", "jsonb_each",
    "jsonb_each_text", "json_each", "json_each_text", "jsonb_typeof",
    "json_typeof", "jsonb_strip_nulls", "jsonb_build_object",
    "json_build_object", "jsonb_build_array", "json_build_array",
    "jsonb_agg", "json_agg", "jsonb_object_agg", "json_object_agg",
    "to_jsonb", "to_json", "jsonb_path_query", "jsonb_path_exists",
    "jsonb_path_query_first",
    # dates and numbers
    "date_part", "age", "justify_days", "justify_hours",
    "justify_interval", "make_date", "make_timestamp", "make_interval",
    "to_date", "to_timestamp", "to_number", "date_bin", "isfinite",
    "width_bucket", "trunc", "sign", "mod", "div", "cbrt", "degrees",
    "radians", "gcd", "lcm", "scale", "num_nonnulls", "num_nulls",
    "clock_timestamp", "statement_timestamp", "transaction_timestamp",
    # aggregates and windows
    "bool_and", "bool_or", "every", "mode", "percentile_cont",
    "percentile_disc", "rank", "dense_rank", "row_number", "ntile",
    "lag", "lead", "first_value", "last_value", "nth_value",
    "cume_dist", "percent_rank", "corr", "covar_pop", "covar_samp",
    "regr_slope", "regr_intercept", "stddev", "stddev_pop",
    "stddev_samp", "var_pop", "var_samp", "variance",
    # sets
    "generate_series",
})

#: Refused even when sqlglot models them natively, and never added to
#: the allow-list: they read or change settings, call other SQL, or
#: touch server state.
_DENIED_PREFIXES = ("pg_", "lo_", "dblink", "txid_", "has_",
                    "query_to_", "table_to_", "cursor_to_", "schema_to_",
                    "database_to_", "current_setting", "set_config")
_DENIED = frozenset({"nextval", "setval", "currval", "lastval",
                     "version", "inet_client_addr", "inet_server_addr",
                     "current_user", "session_user", "current_role",
                     "current_schema", "current_schemas",
                     "current_database", "current_catalog"})


@dataclass(frozen=True)
class CheckedQuery:
    sql: str
    views: Tuple[str, ...]


def _suggest(name: str, candidates: List[str]) -> List[str]:
    return difflib.get_close_matches(name, candidates, n=3, cutoff=0.5)


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name or "").lower()
    try:
        return node.sql_name().lower()
    except Exception:  # pragma: no cover - defensive
        return type(node).__name__.lower()


def _denied(name: str) -> bool:
    return name in _DENIED or any(name.startswith(p)
                                  for p in _DENIED_PREFIXES)


def check_query(sql_text: str, *,
                permitted: Mapping[str, ViewDeclaration],
                not_permitted: Mapping[str, ViewDeclaration],
                row_limit: int) -> CheckedQuery:
    """Validate ``sql_text`` and return the SQL to run: catalog names
    rewritten to their SQL views and the outer query wrapped with
    ``LIMIT row_limit``.  Raises :class:`DataAccessError`."""
    text = (sql_text or "").strip()
    if not text:
        raise DataAccessError("SYNTAX_ERROR", "the query is empty")
    if len(text) > MAX_SQL_CHARS:
        raise DataAccessError(
            "SYNTAX_ERROR",
            f"the query is longer than {MAX_SQL_CHARS} characters")
    try:
        statements = [s for s in sqlglot.parse(text, read="postgres")
                      if s is not None]
    except ParseError as exc:
        first: Dict = (exc.errors or [{}])[0]
        raise DataAccessError(
            "SYNTAX_ERROR",
            f"could not parse the query: {first.get('description') or exc}"
            f" (line {first.get('line')}, column {first.get('col')})",
            position=first.get("col")) from None
    if len(statements) != 1:
        raise DataAccessError(
            "NOT_A_SELECT",
            "send exactly one SELECT statement (no ';'-separated list)")
    tree = statements[0]
    if not isinstance(tree, _ROOT_TYPES):
        raise DataAccessError(
            "NOT_A_SELECT",
            "only SELECT queries (optionally with WITH) are allowed; data "
            "changes go through proposals, never through queries")
    bad = tree.find(*_FORBIDDEN_NODES) if _FORBIDDEN_NODES else None
    if bad is not None:
        raise DataAccessError(
            "NOT_A_SELECT",
            f"'{type(bad).__name__.upper()}' is not allowed in a read-only "
            "query (no INTO, FOR UPDATE, DML or DDL anywhere)")

    # Functions first: a denied function is refused whatever else is wrong.
    for func in tree.find_all(exp.Func):
        name = _function_name(func)
        if _denied(name) or (isinstance(func, exp.Anonymous)
                             and name not in _ALLOWED_ANONYMOUS):
            raise DataAccessError(
                "FUNCTION_NOT_ALLOWED",
                f"function {name}() is not allowed in assistant queries; "
                "use standard aggregate, string, date, numeric, JSON or "
                "regular-expression functions")

    cte_names = {str(c.alias).lower() for c in tree.find_all(exp.CTE)
                 if c.alias}
    known = sorted(set(permitted) | set(not_permitted))
    used: List[str] = []
    for table in list(tree.find_all(exp.Table)):
        name = str(table.name or "").lower()
        if not name:
            continue  # a table function; its function was checked above
        db = str(table.db or "").lower()
        if table.catalog:
            raise DataAccessError(
                "UNKNOWN_VIEW",
                f"'{table.sql(dialect='postgres')}' is not a catalog view; "
                "use '<module>.<view>' names from describe_data",
                suggestions=_suggest(name, known))
        if not db:
            if name in cte_names:
                continue
            raise DataAccessError(
                "UNKNOWN_VIEW",
                f"'{name}' is not a catalog view; qualify it as "
                "'<module>.<view>' (see describe_data)",
                suggestions=_suggest(name, known)
                or [k for k in known if k.endswith("." + name)])
        full = f"{db}.{name}"
        if full in not_permitted and full not in permitted:
            raise DataAccessError(
                "VIEW_NOT_PERMITTED",
                f"you may not read the view {full}")
        view = permitted.get(full)
        if view is None:
            raise DataAccessError(
                "UNKNOWN_VIEW",
                f"'{full}' is not a catalog view",
                suggestions=_suggest(full, known))
        if full not in used:
            used.append(full)
        if not table.alias:
            table.set("alias", exp.TableAlias(
                this=exp.to_identifier(name)))
        table.set("db", exp.to_identifier(view.sql_schema))
        table.set("this", exp.to_identifier(view.sql_view))

    if not used:
        raise DataAccessError(
            "UNKNOWN_VIEW",
            "the query reads no catalog view; name at least one view "
            "from describe_data")
    rendered = tree.sql(dialect="postgres")
    limit = max(1, int(row_limit))
    return CheckedQuery(
        sql=f"SELECT * FROM ({rendered}) AS q LIMIT {limit}",
        views=tuple(used))
