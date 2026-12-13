# Copyright (C) 2026 Retriva.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
# implied.  See the License for the specific language governing
# permissions and limitations under the License.

"""Generic, idempotent PostgreSQL role provisioning.

Provisions non-elevated LOGIN roles through a cluster-administrator
connection at deployment time.  Long-running services NEVER use the
administrator or superuser accounts.  Passwords are passed as
statement parameters (never interpolated into SQL text) and never
appear in logs or output.

Extensions (Retriva Pro) reuse :func:`provision_roles` for their own
runtime identities; the Core bootstrap provisions the migrator and
the Core runtime role only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import psycopg2
from psycopg2 import sql

from retriva.logger import get_logger

_log = get_logger(__name__)

#: Non-elevated posture enforced on every managed role.
_ROLE_FLAGS = "NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION"

#: Dedicated non-login owner of the monitoring aggregate interface
#: (Spec 036 / ADR-041).  It owns only its dedicated `monitoring`
#: schema and the aggregate function; it can never log in and holds
#: no elevated, write, DDL-on-application-schemas, or RLS-bypass
#: capability.
MONITOR_OWNER_ROLE = "retriva_monitor_owner"

_MONITOR_OWNER_FLAGS = ("NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                        "NOREPLICATION NOBYPASSRLS")

#: Spec 053 / ADR-052: non-login owner of every catalog view.  Views
#: are owner-rights views, so the base tables are read as this role;
#: it must never bypass RLS and holds only column-level SELECT grants
#: given by the module migrations.
VIEWS_OWNER_ROLE = "retriva_views_owner"

#: Spec 053: non-login group that receives ``USAGE`` on the view
#: schemas and ``SELECT`` on the catalog views (module migrations grant
#: to it, so they never depend on the optional login role existing).
AGENT_VIEWS_READ_ROLE = "retriva_agent_views_read"

#: Spec 053 architecture §2.1: role-level defaults of the assistant's
#: login reader.  The query service also sets the transaction read-only
#: and its own statement timeout; these are the backstop.
_AGENT_READER_SETTINGS = (
    ("default_transaction_read_only", "on"),
    ("statement_timeout", "5s"),
    ("idle_in_transaction_session_timeout", "10s"),
)
_AGENT_READER_CONNECTION_LIMIT = 4

#: Spec 056 / ADR-053: non-login owner of the write-capture trigger
#: functions.  It holds only INSERT on the capture table, so the
#: SECURITY DEFINER capture can record row changes and nothing else.
WRITE_CAPTURE_ROLE = "retriva_data_write_capture"
#: Spec 056: non-login group the generic write statement runs as.
#: Module migrations grant it exactly the declared column-level
#: INSERT/UPDATE, table-level DELETE and the SELECT a WHERE needs.
AGENT_DATA_WRITE_ROLE = "retriva_agent_data_write"
#: Spec 056: non-login group of the derivation and stamping step and of
#: the write audit; module migrations grant it UPDATE on the derived
#: columns only.
AGENT_DATA_DERIVE_ROLE = "retriva_agent_data_derive"
#: Role-level backstops of the writer login; the write service also
#: sets its own statement timeout per transaction.
_AGENT_WRITER_SETTINGS = (
    ("statement_timeout", "15s"),
    ("idle_in_transaction_session_timeout", "30s"),
)
_AGENT_WRITER_CONNECTION_LIMIT = 4


@dataclass(frozen=True)
class RoleSpec:
    """One role to provision.

    ``password`` is the resolved plaintext credential (env value or
    secret file), or ``None`` when no credential is configured: an
    existing role is then left unchanged (no rotation); a missing
    role cannot be created without a password and the provisioning
    fails with the documented env-variable names.  The plaintext
    value MUST NOT be logged, rendered, or stored anywhere else.
    """

    role_name: str
    password: Optional[str]
    password_env: Tuple[str, str]


def _password_env_names(role: str) -> Tuple[str, str]:
    """Canonical env-variable names for a platform role credential."""
    return (f"RETRIVA_PG_{role.upper()}_PASSWORD",
            f"RETRIVA_PG_{role.upper()}_PASSWORD_FILE")


def _role_exists(conn, role_name: str) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s",
                    (role_name,))
        return cur.fetchone() is not None


def _is_elevated(conn, role_name: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT rolsuper, rolcreaterole, rolcreatedb "
            "FROM pg_roles WHERE rolname = %s", (role_name,))
        row = cur.fetchone()
        if row is None:
            return False
        return bool(row[0] or row[1] or row[2])


def provision_roles(conn, specs: List[RoleSpec]) -> Dict[str, List[str]]:
    """Create or update LOGIN roles; returns a summary WITHOUT
    credentials.  Idempotent: existing roles keep their identity and
    a configured password rotates the role password; an existing
    role without a configured password is left unchanged; a
    pre-existing role carrying elevated privileges is refused, never
    managed; a missing role without a configured password fails with
    the documented env-variable names.  ``conn`` must be an
    autocommit cluster-admin connection."""
    created: List[str] = []
    updated: List[str] = []
    unchanged: List[str] = []
    for spec in specs:
        exists = _role_exists(conn, spec.role_name)
        if exists and _is_elevated(conn, spec.role_name):
            raise RuntimeError(
                f"role '{spec.role_name}' already exists with "
                "elevated privileges; refusing to manage it")
        if exists:
            if spec.password is None:
                unchanged.append(spec.role_name)
                continue
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL("ALTER ROLE {} LOGIN PASSWORD %s "
                            + _ROLE_FLAGS).format(
                                sql.Identifier(spec.role_name)),
                    (spec.password,))
            updated.append(spec.role_name)
        else:
            if spec.password is None:
                raise RuntimeError(
                    f"role '{spec.role_name}' does not exist and no "
                    "password is configured (set "
                    f"{spec.password_env[0]} or {spec.password_env[1]})")
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s "
                            + _ROLE_FLAGS).format(
                                sql.Identifier(spec.role_name)),
                    (spec.password,))
            created.append(spec.role_name)
    _log.info("PostgreSQL roles provisioned: created=%s updated=%s "
              "unchanged=%s", created, updated, unchanged)
    return {"created": created, "updated": updated,
            "unchanged": unchanged}


def provision_monitor_owner(conn, migrator_role: str,
                            role_name: str = MONITOR_OWNER_ROLE) -> str:
    """Provision the dedicated non-login owner role of the monitoring
    aggregate interface (Spec 036 / ADR-041).  Idempotent: a missing
    role is created with the exact non-elevated NOLOGIN posture; an
    existing role is accepted only when its posture matches exactly
    (never silently redefined, never managed when divergent); the
    membership that lets the migrator ``SET ROLE`` into it (required
    to create the interface objects it owns) is granted idempotently.
    Runs on an autocommit cluster-admin connection.  Returns
    ``"created"`` or ``"existing"``; never returns or logs
    credentials (this role has none)."""
    exists = _role_exists(conn, role_name)
    if exists:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT rolcanlogin, rolsuper, rolcreaterole, "
                "rolcreatedb, rolreplication, rolbypassrls "
                "FROM pg_roles WHERE rolname = %s", (role_name,))
            row = cur.fetchone()
        if tuple(bool(value) for value in row) != (False,) * 6:
            raise RuntimeError(
                f"role '{role_name}' already exists with a divergent "
                "posture (expected NOLOGIN NOSUPERUSER NOCREATEDB "
                "NOCREATEROLE NOREPLICATION NOBYPASSRLS); refusing to "
                "manage it")
    else:
        with conn.cursor() as cur:
            cur.execute(
                sql.SQL("CREATE ROLE {} " + _MONITOR_OWNER_FLAGS).format(
                    sql.Identifier(role_name)))
    with conn.cursor() as cur:
        cur.execute(
            sql.SQL("GRANT {} TO {}").format(
                sql.Identifier(role_name), sql.Identifier(migrator_role)))
    _log.info("monitoring owner role provisioned: role=%s state=%s",
              role_name, "existing" if exists else "created")
    return "existing" if exists else "created"


def provision_nologin_role(conn, role_name: str, *,
                           member_role: Optional[str] = None) -> str:
    """Provision a non-login, non-elevated role (Spec 053): created with
    the exact NOLOGIN posture when missing, accepted only when an
    existing role has exactly that posture (never redefined).  When
    ``member_role`` is given it is granted membership (the migrator, so
    it can ``SET ROLE`` / ``ALTER … OWNER TO`` the role).  Returns
    ``"created"`` or ``"existing"``."""
    exists = _role_exists(conn, role_name)
    if exists:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT rolcanlogin, rolsuper, rolcreaterole, "
                "rolcreatedb, rolreplication, rolbypassrls "
                "FROM pg_roles WHERE rolname = %s", (role_name,))
            row = cur.fetchone()
        if tuple(bool(value) for value in row) != (False,) * 6:
            raise RuntimeError(
                f"role '{role_name}' already exists with a divergent "
                "posture (expected NOLOGIN NOSUPERUSER NOCREATEDB "
                "NOCREATEROLE NOREPLICATION NOBYPASSRLS); refusing to "
                "manage it")
    else:
        with conn.cursor() as cur:
            cur.execute(
                sql.SQL("CREATE ROLE {} " + _MONITOR_OWNER_FLAGS).format(
                    sql.Identifier(role_name)))
    if member_role:
        with conn.cursor() as cur:
            cur.execute(
                sql.SQL("GRANT {} TO {}").format(
                    sql.Identifier(role_name), sql.Identifier(member_role)))
    _log.info("non-login role provisioned: role=%s state=%s",
              role_name, "existing" if exists else "created")
    return "existing" if exists else "created"


def provision_agent_reader(conn, settings) -> str:
    """Provision the assistant's read-only login role (Spec 053 §6,
    architecture §2.1) when its password is configured.  The role gets
    no table privilege here: it only joins the
    ``retriva_agent_views_read`` group, to which module migrations grant
    the catalog views.  Role-level defaults make every session read-only
    with short timeouts.  Returns ``"created"``, ``"updated"`` or
    ``"skipped"`` (no password configured: the capability is off)."""
    role = settings.agent_reader_user
    if not settings.has_password("agent_reader"):
        _log.info("agent reader role not provisioned (no password "
                  "configured; Spec 053 query capability off)")
        return "skipped"
    summary = provision_roles(conn, [RoleSpec(
        role_name=role,
        password=settings.resolved_password("agent_reader"),
        password_env=_password_env_names("agent_reader"))])
    ident = sql.Identifier(role)
    with conn.cursor() as cur:
        cur.execute(sql.SQL(
            "ALTER ROLE {} NOBYPASSRLS CONNECTION LIMIT {}").format(
                ident, sql.Literal(_AGENT_READER_CONNECTION_LIMIT)))
        for name, value in _AGENT_READER_SETTINGS:
            cur.execute(sql.SQL("ALTER ROLE {} SET {} = {}").format(
                ident, sql.Identifier(name), sql.Literal(value)))
        cur.execute(sql.SQL("GRANT {} TO {}").format(
            sql.Identifier(AGENT_VIEWS_READ_ROLE), ident))
    return "created" if role in summary.get("created", []) else "updated"


def provision_agent_writer(conn, settings) -> str:
    """Provision the assistant's generic-write login role (Spec 056 §4
    W-2) when its password is configured.  ``NOINHERIT``: as itself it
    holds nothing; the write service ``SET LOCAL ROLE``s into the write
    group for the statement and into the derive group for derivation,
    capture reads and the audit.  Returns ``"created"``, ``"updated"``
    or ``"skipped"`` (no password: the capability is off)."""
    role = settings.agent_writer_user
    if not settings.has_password("agent_writer"):
        _log.info("agent writer role not provisioned (no password "
                  "configured; Spec 056 generic writes off)")
        return "skipped"
    summary = provision_roles(conn, [RoleSpec(
        role_name=role,
        password=settings.resolved_password("agent_writer"),
        password_env=_password_env_names("agent_writer"))])
    ident = sql.Identifier(role)
    with conn.cursor() as cur:
        cur.execute(sql.SQL(
            "ALTER ROLE {} NOINHERIT NOBYPASSRLS CONNECTION LIMIT {}").format(
                ident, sql.Literal(_AGENT_WRITER_CONNECTION_LIMIT)))
        for name, value in _AGENT_WRITER_SETTINGS:
            cur.execute(sql.SQL("ALTER ROLE {} SET {} = {}").format(
                ident, sql.Identifier(name), sql.Literal(value)))
        for group in (AGENT_DATA_WRITE_ROLE, AGENT_DATA_DERIVE_ROLE):
            cur.execute(sql.SQL("GRANT {} TO {}").format(
                sql.Identifier(group), ident))
    return "created" if role in summary.get("created", []) else "updated"


def restrict_database_create(conn, database: str,
                             migrator_role: str) -> None:
    """Only the migrator may create schemas in the application
    database; PUBLIC (and therefore every application role) never
    can."""
    db_ident = sql.Identifier(database)
    with conn.cursor() as cur:
        cur.execute(sql.SQL(
            "REVOKE CREATE ON DATABASE {} FROM PUBLIC").format(db_ident))
        cur.execute(sql.SQL(
            "GRANT CREATE ON DATABASE {} TO {}").format(
                db_ident, sql.Identifier(migrator_role)))
    _log.info("database CREATE privilege restricted to the migrator "
              "role (database=%s)", database)


def _connect_admin(connection_kwargs: Dict):
    """Connect as the cluster administrator (autocommit)."""
    conn = psycopg2.connect(**connection_kwargs)
    conn.autocommit = True
    return conn


def bootstrap_platform(settings) -> Dict:
    """Provision the Core platform roles (migrator, Core runtime) and
    the database-level CREATE restriction.  Idempotent.  Runs once at
    deployment through the Core bootstrap one-shot; never at
    application runtime."""
    if not settings.has_password("admin"):
        pw_env, pw_file_env = _password_env_names("admin")
        raise RuntimeError(
            "platform bootstrap requires the cluster-admin credential "
            f"(set {pw_env} or {pw_file_env})")
    specs = [
        RoleSpec(
            role_name=settings.migrator_user,
            password=(settings.resolved_password("migrator")
                      if settings.has_password("migrator") else None),
            password_env=_password_env_names("migrator")),
        RoleSpec(
            role_name=settings.core_user,
            password=(settings.resolved_password("core")
                      if settings.has_password("core") else None),
            password_env=_password_env_names("core")),
    ]
    conn = _connect_admin(settings.connection_kwargs("admin"))
    try:
        summary = provision_roles(conn, specs)
        summary["monitor_owner"] = provision_monitor_owner(
            conn, settings.migrator_user)
        # Spec 053: the catalog-view owner (the migrator can hand views
        # to it) and the view-read group always exist, so module
        # migrations can grant to them whether or not the optional
        # login reader is configured.
        summary["views_owner"] = provision_nologin_role(
            conn, VIEWS_OWNER_ROLE, member_role=settings.migrator_user)
        summary["agent_views_read"] = provision_nologin_role(
            conn, AGENT_VIEWS_READ_ROLE)
        summary["agent_reader"] = provision_agent_reader(conn, settings)
        # Spec 056: the write groups and the capture owner always exist,
        # so module migrations can grant to them whether or not the
        # optional writer login is configured.  The write group reads
        # catalog views (a WHERE may filter through them).
        summary["data_write_capture"] = provision_nologin_role(
            conn, WRITE_CAPTURE_ROLE, member_role=settings.migrator_user)
        summary["agent_data_write"] = provision_nologin_role(
            conn, AGENT_DATA_WRITE_ROLE)
        summary["agent_data_derive"] = provision_nologin_role(
            conn, AGENT_DATA_DERIVE_ROLE)
        with conn.cursor() as cur:
            cur.execute(sql.SQL("GRANT {} TO {}").format(
                sql.Identifier(AGENT_VIEWS_READ_ROLE),
                sql.Identifier(AGENT_DATA_WRITE_ROLE)))
        summary["agent_writer"] = provision_agent_writer(conn, settings)
        restrict_database_create(
            conn, settings.database, settings.migrator_user)
    finally:
        conn.close()
    summary["database"] = settings.database
    return summary
