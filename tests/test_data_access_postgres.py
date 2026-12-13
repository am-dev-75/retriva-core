# SPDX-License-Identifier: Apache-2.0
"""Spec 053 Phase 1 against a REAL PostgreSQL (no mocks): role posture,
view validation, the database-level read-only and tenant boundaries,
limits, save_as and the audit (acceptance A-1 to A-13).

A test module ``testmod`` stands in for a module migration, applied by
the migrator exactly as a module stream would: base tables with FORCE
RLS and a SELECT policy for ``retriva_views_owner``, column grants, and
owner-rights views in ``views_test`` handed to the views owner.
"""

from __future__ import annotations

import logging
import time
from types import SimpleNamespace

import pytest

psycopg2 = pytest.importorskip("psycopg2")
pytest.importorskip("sqlglot")

from pydantic import SecretStr  # noqa: E402

from retriva.change_sets.service import default_role_checker  # noqa: E402
from retriva.data_access import views as catalog  # noqa: E402
from retriva.data_access.errors import DataAccessError  # noqa: E402
from retriva.data_access.migrations import data_access_provider  # noqa: E402
from retriva.data_access.service import QueryLimits, QueryService  # noqa: E402
from retriva.data_access.views import (  # noqa: E402
    ViewColumn,
    ViewDeclaration,
)
from retriva.infrastructure.postgres import bootstrap as pg_bs  # noqa: E402
from retriva.infrastructure.postgres.migrations import (  # noqa: E402
    load_provider_registry,
    upgrade as framework_upgrade,
)

DB = "retriva_pg_test_data_access"
T, T2 = "tenant-a", "tenant-b"
UNIQUE_NAME = "Unique-Name-7f3a"  # must never appear in logs or audit

MODULE_SQL = """
CREATE SCHEMA testmod AUTHORIZATION retriva_migrator;
CREATE TABLE testmod.items (
    tenant_id TEXT NOT NULL, name TEXT NOT NULL, vat TEXT,
    secret TEXT);
ALTER TABLE testmod.items ENABLE ROW LEVEL SECURITY;
ALTER TABLE testmod.items FORCE ROW LEVEL SECURITY;
CREATE POLICY views_owner_read ON testmod.items FOR SELECT
    TO retriva_views_owner
    USING (tenant_id = current_setting('app.current_tenant', true));
CREATE TABLE testmod.loose (tenant_id TEXT NOT NULL, name TEXT);
GRANT USAGE ON SCHEMA testmod TO retriva_views_owner;
GRANT SELECT (tenant_id, name, vat) ON testmod.items TO retriva_views_owner;
GRANT SELECT (tenant_id, name) ON testmod.loose TO retriva_views_owner;

CREATE SCHEMA views_test AUTHORIZATION retriva_migrator;
GRANT USAGE, CREATE ON SCHEMA views_test TO retriva_views_owner;
GRANT USAGE ON SCHEMA views_test TO retriva_agent_views_read;

CREATE VIEW views_test.items WITH (security_barrier = true) AS
    SELECT tenant_id, name, vat FROM testmod.items;
ALTER VIEW views_test.items OWNER TO retriva_views_owner;
GRANT SELECT ON views_test.items TO retriva_agent_views_read;

CREATE VIEW views_test.bad_columns WITH (security_barrier = true) AS
    SELECT tenant_id, name FROM testmod.items;
ALTER VIEW views_test.bad_columns OWNER TO retriva_views_owner;

CREATE VIEW views_test.not_forced WITH (security_barrier = true) AS
    SELECT tenant_id, name FROM testmod.loose;
ALTER VIEW views_test.not_forced OWNER TO retriva_views_owner;

CREATE VIEW views_test.wrong_owner WITH (security_barrier = true) AS
    SELECT tenant_id, name FROM testmod.items;

CREATE VIEW views_test.no_barrier AS
    SELECT tenant_id, name FROM testmod.items;
ALTER VIEW views_test.no_barrier OWNER TO retriva_views_owner;

CREATE VIEW views_test.undeclared WITH (security_barrier = true) AS
    SELECT tenant_id, name FROM testmod.items;
ALTER VIEW views_test.undeclared OWNER TO retriva_views_owner;
GRANT SELECT ON views_test.undeclared TO retriva_agent_views_read;
"""


def _decl(name, sql_view, cols, version=1, perm="test:data.read"):
    return ViewDeclaration(
        name=name, sql_schema="views_test", sql_view=sql_view,
        description=f"test view {name}",
        columns=tuple(ViewColumn(c, "text", f"column {c}") for c in cols),
        keys=(), read_permission=perm, version=version, module="test")


ITEMS = _decl("test.items", "items", ("tenant_id", "name", "vat"))
DECLS = [
    ITEMS,
    _decl("test.bad_columns", "bad_columns", ("tenant_id", "name", "vat")),
    _decl("test.not_forced", "not_forced", ("tenant_id", "name")),
    _decl("test.wrong_owner", "wrong_owner", ("tenant_id", "name")),
    _decl("test.no_barrier", "no_barrier", ("tenant_id", "name")),
    _decl("test.missing", "missing", ("tenant_id", "name")),
]


@pytest.fixture(scope="module")
def da_db(pg_platform_stack):
    base = pg_platform_stack.fresh_database(DB)
    settings = base.model_copy(update={
        "agent_reader_password": SecretStr("reader-test-pw")})
    summary = pg_bs.bootstrap_platform(settings)
    registry = load_provider_registry("")
    registry.register_core_stream(data_access_provider())
    result = framework_upgrade(registry, settings)
    assert [a["version"] for a in
            result["core.data_access"][0]["applied"]] == [1, 2, 3]
    mig = psycopg2.connect(**settings.connection_kwargs("migrator"))
    try:
        with mig:
            with mig.cursor() as cur:
                cur.execute(MODULE_SQL)
    finally:
        mig.close()
    admin = pg_platform_stack.admin(DB)
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.executemany(
            "INSERT INTO testmod.items VALUES (%s, %s, %s, %s)",
            [(T, "Acme Srl", "IT001", "s1"), (T, "Acme S.p.A.", "IT001", "s2"),
             (T, UNIQUE_NAME, "IT002", "s3"), (T2, "Other Co", "IT001", "s4")])
    admin.close()
    return SimpleNamespace(settings=settings, stack=pg_platform_stack,
                           summary=summary, registry=registry)


@pytest.fixture
def svc(da_db):
    catalog.reset_catalog_for_tests()
    catalog.register_views(DECLS)
    saved = []

    def save_attachment(**kwargs):
        saved.append(kwargs)
        return SimpleNamespace(attachment_id="att_" + str(len(saved)))

    service = QueryService(
        da_db.settings,
        limits=QueryLimits(statement_timeout_ms=500, row_cap=2,
                           byte_cap=32 * 1024, save_row_cap=3),
        can=default_role_checker(["test:*"]),
        save_attachment=save_attachment)
    yield SimpleNamespace(service=service, saved=saved, db=da_db)
    catalog.reset_catalog_for_tests()


def _admin_rows(db, sql, params=()):
    conn = db.stack.admin(DB)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    finally:
        conn.close()


# -- bootstrap ---------------------------------------------------------------

def test_role_posture(svc):
    rows = dict((r[0], r[1:]) for r in _admin_rows(
        svc.db,
        "SELECT rolname, rolcanlogin, rolsuper, rolbypassrls, "
        "rolconnlimit, coalesce(rolconfig, '{}') FROM pg_roles "
        "WHERE rolname IN ('retriva_views_owner', "
        "'retriva_agent_views_read', 'retriva_agent_reader')"))
    assert rows["retriva_views_owner"][:3] == (False, False, False)
    assert rows["retriva_agent_views_read"][:3] == (False, False, False)
    login, sup, bypass, limit, config = rows["retriva_agent_reader"]
    assert (login, sup, bypass, limit) == (True, False, False, 4)
    assert "default_transaction_read_only=on" in config
    assert any(c.startswith("statement_timeout=") for c in config)
    assert svc.db.summary["agent_reader"] in ("created", "updated")


def test_reader_has_no_table_privilege(svc):
    [(direct, through_view)] = _admin_rows(
        svc.db,
        "SELECT has_table_privilege('retriva_agent_reader', "
        "'testmod.items', 'SELECT'), has_table_privilege("
        "'retriva_agent_reader', 'views_test.items', 'SELECT')")
    assert direct is False and through_view is True


def test_reader_skipped_without_password(pg_platform_stack):
    settings = pg_platform_stack.settings
    conn = pg_bs._connect_admin(settings.connection_kwargs("admin"))
    try:
        assert pg_bs.provision_agent_reader(
            conn, settings.model_copy(update={
                "agent_reader_password": SecretStr("")})) == "skipped"
    finally:
        conn.close()


# -- A-1, A-2, A-3: catalog validation ---------------------------------------------

def test_validation_excludes_invalid_views_with_reasons(svc):
    status = svc.service.status()
    invalid = status["invalid_views"]
    assert set(invalid) == {"test.bad_columns", "test.not_forced",
                            "test.wrong_owner", "test.no_barrier",
                            "test.missing"}
    assert "columns differ" in invalid["test.bad_columns"]
    assert "row-level security" in invalid["test.not_forced"]
    assert "owned by retriva_migrator" in invalid["test.wrong_owner"]
    assert "security_barrier" in invalid["test.no_barrier"]
    assert "does not exist" in invalid["test.missing"]
    assert status["valid_views"] == 1
    listed = svc.service.list_views("alice")
    assert [v["name"] for v in listed["views"]] == ["test.items"]


def test_bypassrls_owner_is_rejected(svc):
    from retriva.data_access.validation import validate_views
    admin = svc.db.stack.admin(DB)
    admin.autocommit = True
    try:
        with admin.cursor() as cur:
            cur.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles "
                        "WHERE rolname = 'test_bypass_owner') THEN "
                        "CREATE ROLE test_bypass_owner NOLOGIN BYPASSRLS; "
                        "END IF; END $$")
            cur.execute("CREATE OR REPLACE VIEW views_test.bypass_owned "
                        "WITH (security_barrier = true) AS SELECT "
                        "tenant_id, name FROM testmod.items")
            cur.execute("ALTER VIEW views_test.bypass_owned OWNER TO "
                        "test_bypass_owner")
        decl = _decl("test.bypass_owned", "bypass_owned",
                     ("tenant_id", "name"))
        invalid = validate_views(admin, [decl],
                                 owner_role="test_bypass_owner")
        assert "bypasses RLS" in invalid["test.bypass_owned"]
    finally:
        admin.close()


def test_digest_changes_with_version():
    a = catalog.catalog_digest([ITEMS])
    b = catalog.catalog_digest([_decl("test.items", "items",
                                      ("tenant_id", "name", "vat"),
                                      version=2)])
    assert a != b


def test_nothing_is_offered_before_validation():
    catalog.reset_catalog_for_tests()
    catalog.register_views([ITEMS])
    assert catalog.valid_views() == []
    catalog.reset_catalog_for_tests()


# -- queries -------------------------------------------------------------------------

def test_duplicate_vat_query_end_to_end(svc):
    out = svc.service.run(
        sql="select vat, count(*) as n, string_agg(name, ' | ' order by "
            "name) as names from test.items group by vat having count(*) > 1",
        tenant_id=T, principal="alice", session_id="sess-1",
        purpose="find duplicate VAT numbers")
    assert out["columns"] == ["vat", "n", "names"]
    assert out["rows"] == [["IT001", 2, "Acme S.p.A. | Acme Srl"]]
    assert out["truncated"] is False
    assert out["query_id"].startswith("q_")


def test_A5_database_refuses_writes_even_past_the_parser(svc):
    svc.service.ensure_validated()
    for sql in ("INSERT INTO views_test.items VALUES ('tenant-a','x','y')",
                "DELETE FROM views_test.items",
                "UPDATE testmod.items SET name = 'x'",
                "CREATE TABLE views_test.evil (x int)"):
        with pytest.raises(DataAccessError):
            svc.service._execute(sql, T)
    [(count,)] = _admin_rows(svc.db, "SELECT count(*) FROM testmod.items")
    assert count == 4


def test_A6_database_refuses_base_tables_and_undeclared_views(svc):
    for sql in ("SELECT * FROM testmod.items",
                "SELECT secret FROM testmod.items",
                "SELECT * FROM data_access.query_audit"):
        with pytest.raises(DataAccessError) as info:
            svc.service._execute(sql, T)
        assert info.value.code == "UNKNOWN_VIEW"
    # An undeclared view is refused by the parser (it is not in the
    # catalog) even though the database would serve it.
    with pytest.raises(DataAccessError) as info:
        svc.service.run(sql="select * from test.undeclared", tenant_id=T,
                        principal="alice")
    assert info.value.code == "UNKNOWN_VIEW"


def test_A8_tenant_isolation(svc):
    def names(tenant, where=""):
        out = svc.service.run(
            sql="select name from test.items " + where + " order by name",
            tenant_id=tenant, principal="alice")
        return [r[0] for r in out["rows"]]
    assert names(T2) == ["Other Co"]
    assert names(T, "where tenant_id = 'tenant-b'") == []
    assert "Other Co" not in names(T, "where vat = 'IT001'")
    conn = psycopg2.connect(**svc.db.settings.connection_kwargs(
        "agent_reader"))
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM views_test.items")
            assert cur.fetchone()[0] == 0  # no tenant set: no rows
    finally:
        conn.close()


def test_A9_timeout_is_typed_and_leaves_no_transaction(svc):
    started = time.monotonic()
    with pytest.raises(DataAccessError) as info:
        svc.service.run(
            sql="select count(*) from test.items a, "
                "generate_series(1, 400000000) g",
            tenant_id=T, principal="alice")
    assert info.value.code == "TIMEOUT"
    assert time.monotonic() - started < 0.5 + 1.5
    rows = _admin_rows(
        svc.db, "SELECT count(*) FROM pg_stat_activity WHERE usename = "
        "'retriva_agent_reader' AND state LIKE 'idle in transaction%%'")
    assert rows[0][0] == 0


def test_A10_row_cap_byte_cap_and_save_as(svc):
    out = svc.service.run(sql="select name, vat from test.items order by "
                          "name", tenant_id=T, principal="alice")
    assert len(out["rows"]) == 2 and out["truncated"] is True
    assert "note" in out
    tiny = QueryService(
        svc.db.settings,
        limits=QueryLimits(statement_timeout_ms=500, row_cap=50,
                           byte_cap=40, save_row_cap=3),
        can=default_role_checker(["test:*"]))
    small = tiny.run(sql="select name from test.items", tenant_id=T,
                     principal="alice")
    assert small["truncated"] is True and len(small["rows"]) < 3
    saved = svc.service.run(
        sql="select name, vat from test.items order by name", tenant_id=T,
        principal="alice", session_id="sess-1", save_as="items.csv")
    assert saved["saved_attachment_id"] == "att_1"
    call = svc.saved[-1]
    assert call["origin"] == "DERIVED" and call["media_type"] == "text/csv"
    assert call["provenance"]["query_id"] == saved["query_id"]
    assert call["provenance"]["views"] == ["test.items"]
    lines = call["content"].decode().strip().splitlines()
    assert lines[0] == "name,vat" and len(lines) == 4  # header + 3 rows
    with pytest.raises(DataAccessError) as info:
        svc.service.run(sql="select name from test.items", tenant_id=T,
                        principal="alice", session_id="s",
                        save_as="../etc/passwd")
    assert info.value.code == "INVALID_SAVE_NAME"


def test_A11_audit_row_per_call_without_values(svc, caplog):
    caplog.set_level(logging.DEBUG)
    out = svc.service.run(
        sql="select name from test.items where vat = 'IT002'",
        tenant_id=T, principal="alice", session_id="sess-9",
        correlation_id="corr-1", purpose="audit test")
    assert out["rows"] == [[UNIQUE_NAME]]
    with pytest.raises(DataAccessError):
        svc.service.run(sql="select nope from test.items", tenant_id=T,
                        principal="alice", session_id="sess-9")
    rows = _admin_rows(
        svc.db,
        "SELECT query_id, outcome, views, sql_text, row_count, purpose, "
        "session_id, correlation_id FROM data_access.query_audit "
        "WHERE session_id = 'sess-9' ORDER BY created_at")
    assert len(rows) == 2
    ok, failed = rows
    assert ok[0] == out["query_id"] and ok[1] == "OK"
    assert ok[2] == ["test.items"] and ok[4] == 1
    assert ok[5] == "audit test" and ok[7] == "corr-1"
    assert failed[1] == "UNKNOWN_COLUMN"
    flat = " ".join(str(v) for r in rows for v in r)
    assert UNIQUE_NAME not in flat
    assert UNIQUE_NAME not in caplog.text


def test_A13_view_permission(svc):
    deny = QueryService(
        svc.db.settings, limits=QueryLimits(),
        can=default_role_checker(["other:*"]))
    with pytest.raises(DataAccessError) as info:
        deny.run(sql="select name from test.items", tenant_id=T,
                 principal="bob")
    assert info.value.code == "VIEW_NOT_PERMITTED"
    assert deny.list_views("bob")["views"] == []


def test_unavailable_without_reader_credential(svc):
    service = QueryService(
        svc.db.settings.model_copy(update={
            "agent_reader_password": SecretStr("")}),
        limits=QueryLimits(), can=default_role_checker())
    with pytest.raises(DataAccessError) as info:
        service.run(sql="select name from test.items", tenant_id=T,
                    principal="alice")
    assert info.value.code == "UNAVAILABLE"


# -- module data tenant (Spec 053 fix, found by Spec 054 A-8) ----------------

def test_module_views_are_read_in_the_module_tenant(svc):
    """A module whose rows are keyed by its own tenant (the CRM
    Assistant) declares it; the request's Core tenant ("default" on a
    deployment) would otherwise see no row at all."""
    def names(core_tenant):
        out = svc.service.run(sql="select name from test.items order by "
                                  "name", tenant_id=core_tenant,
                              principal="alice")
        return [r[0] for r in out["rows"]]
    assert names("default") == []            # the defect: wrong tenant
    catalog.register_tenant_resolver("test", lambda core: T2)
    assert names("default") == ["Other Co"]
    # The resolver decides; the Core tenant cannot widen the scope.
    assert names(T) == ["Other Co"]


def test_failing_resolver_is_unavailable(svc):
    def broken(_core):
        raise RuntimeError("no tenant")
    catalog.register_tenant_resolver("test", broken)
    with pytest.raises(DataAccessError) as info:
        svc.service.run(sql="select name from test.items", tenant_id=T,
                        principal="alice")
    assert info.value.code == "UNAVAILABLE"


def test_data_tenant_rules():
    from retriva.data_access.service import data_tenant
    catalog.reset_catalog_for_tests()
    try:
        assert data_tenant((), "core") == "core"
        assert data_tenant(("a.x",), "core") == "core"
        catalog.register_tenant_resolver("a", lambda core: "tenant-a")
        catalog.register_tenant_resolver("b", lambda core: "tenant-b")
        catalog.register_tenant_resolver("c", lambda core: "tenant-a")
        assert data_tenant(("a.x", "a.y"), "core") == "tenant-a"
        assert data_tenant(("a.x", "c.z"), "core") == "tenant-a"
        with pytest.raises(DataAccessError) as info:
            data_tenant(("a.x", "b.y"), "core")
        assert info.value.code == "QUERY_FAILED"
        with pytest.raises(DataAccessError):
            data_tenant(("a.x", "d.y"), "core")       # d: Core tenant
        with pytest.raises(ValueError):
            catalog.register_tenant_resolver("a.b", lambda core: "x")
    finally:
        catalog.reset_catalog_for_tests()
