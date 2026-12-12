# SPDX-License-Identifier: Apache-2.0
"""Start-up validation of declared views against PostgreSQL (Spec 053
§5.1; architecture §2.1; acceptance A-1, A-2).

A declared view is offered only when the database confirms that:

- it exists in its declared ``views_<module>`` schema and is a view;
- it is owned by ``retriva_views_owner``, which is neither superuser
  nor ``BYPASSRLS``;
- it was created ``WITH (security_barrier = true)``;
- its columns are exactly the declared ones;
- every base table it reads has row-level security enabled and forced;
  a base relation that is itself a view must be another catalog view.

Anything else excludes the view, with a reason reported in the status
endpoint; it never widens what the model can see.
"""

from __future__ import annotations

from typing import Dict, Iterable

from retriva.data_access.views import ViewDeclaration

VIEWS_OWNER_ROLE = "retriva_views_owner"


def _reason_for(cur, view: ViewDeclaration, owner_role: str) -> str:
    cur.execute(
        "SELECT c.oid, c.relkind, pg_get_userbyid(c.relowner) AS owner, "
        "coalesce(c.reloptions, '{}') AS options "
        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = %s AND c.relname = %s",
        (view.sql_schema, view.sql_view))
    row = cur.fetchone()
    if row is None:
        return (f"{view.sql_schema}.{view.sql_view} does not exist")
    oid, relkind, owner, options = row
    if relkind != "v":
        return f"{view.sql_schema}.{view.sql_view} is not a view"
    if owner != owner_role:
        return f"owned by {owner}, expected {owner_role}"
    cur.execute("SELECT rolsuper, rolbypassrls FROM pg_roles "
                "WHERE rolname = %s", (owner,))
    role = cur.fetchone()
    if role is None or role[0] or role[1]:
        return f"owner {owner} is superuser or bypasses RLS"
    if "security_barrier=true" not in [str(o).lower() for o in options]:
        return "view is not declared WITH (security_barrier = true)"
    cur.execute(
        "SELECT attname FROM pg_attribute WHERE attrelid = %s "
        "AND attnum > 0 AND NOT attisdropped", (oid,))
    actual = {r[0] for r in cur.fetchall()}
    declared = {c.name for c in view.columns}
    if actual != declared:
        missing = sorted(declared - actual)
        extra = sorted(actual - declared)
        parts = []
        if missing:
            parts.append(f"declared but missing: {missing}")
        if extra:
            parts.append(f"present but undeclared: {extra}")
        return "columns differ (" + "; ".join(parts) + ")"
    cur.execute(
        "SELECT DISTINCT n.nspname, c.relname, c.relkind, "
        "c.relrowsecurity, c.relforcerowsecurity "
        "FROM pg_rewrite r "
        "JOIN pg_depend d ON d.objid = r.oid AND d.classid = "
        "'pg_rewrite'::regclass "
        "JOIN pg_class c ON c.oid = d.refobjid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE r.ev_class = %s AND d.refobjid <> %s", (oid, oid))
    bases = cur.fetchall()
    if not bases:
        return "reads no base table"
    for nsp, rel, kind, rls, forced in bases:
        if kind in ("r", "p"):
            if not (rls and forced):
                return (f"base table {nsp}.{rel} does not force "
                        "row-level security")
        elif kind == "v":
            if not str(nsp).startswith("views_"):
                return (f"reads view {nsp}.{rel}, which is not a "
                        "catalog view")
        else:
            return f"reads {nsp}.{rel} of unsupported kind {kind!r}"
    return ""


def validate_views(conn, views: Iterable[ViewDeclaration], *,
                   owner_role: str = VIEWS_OWNER_ROLE) -> Dict[str, str]:
    """Return ``{view name: reason}`` for every declared view that is
    NOT valid.  Read-only; any role can read the system catalogs."""
    invalid: Dict[str, str] = {}
    with conn.cursor() as cur:
        for view in views:
            try:
                reason = _reason_for(cur, view, owner_role)
            except Exception as exc:  # a catalog read failed: exclude
                conn.rollback()
                reason = f"validation failed: {type(exc).__name__}"
            if reason:
                invalid[view.name] = reason
    return invalid
