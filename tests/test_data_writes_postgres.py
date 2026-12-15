# SPDX-License-Identifier: Apache-2.0
"""Spec 056 Phase 1 against a REAL PostgreSQL (no mocks): role posture,
writable-table validation, the exact preview in a rolled-back
transaction, derivation and stamping, STALE on a changed row, the
database boundary of the writer role, tenant isolation, row caps,
idempotent commit and the audit (acceptance A-1 to A-7, Core side).

A test module ``testw`` stands in for a module migration: two tables
with FORCE RLS, policies for the write and derive groups, the declared
column grants and the two Core triggers.
"""

from __future__ import annotations

from types import SimpleNamespace

import json

import pytest

psycopg2 = pytest.importorskip("psycopg2")
pytest.importorskip("sqlglot")

from pydantic import SecretStr  # noqa: E402

from retriva.change_sets.operations import (  # noqa: E402
    CommitContext,
    ItemResult,
    OperationRegistry,
    PrepareContext,
    PreparationInvalid,
)
from retriva.change_sets.service import default_role_checker  # noqa: E402
from retriva.data_access import views as view_catalog  # noqa: E402
from retriva.data_access import writes as catalog  # noqa: E402
from retriva.data_access.errors import DataAccessError  # noqa: E402
from retriva.data_access.migrations import data_access_provider  # noqa: E402
from retriva.data_access.write_operation import (  # noqa: E402
    OPERATION_ID,
    build_operation,
    register_write_operation,
)
from retriva.data_access.write_service import (  # noqa: E402
    WriteLimits,
    WriteService,
)
from retriva.data_access.writes import (  # noqa: E402
    WritableColumn,
    WritableTable,
)
from retriva.infrastructure.postgres import bootstrap as pg_bs  # noqa: E402
from retriva.infrastructure.postgres.migrations import (  # noqa: E402
    load_provider_registry,
    upgrade as framework_upgrade,
)

DB = "retriva_pg_test_data_writes"
T, T2 = "tenant-a", "tenant-b"

GROUPS = "retriva_agent_data_write, retriva_agent_data_derive"
MODULE_SQL = f"""
CREATE SCHEMA testw AUTHORIZATION retriva_migrator;
CREATE TABLE testw.items (
    item_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    city TEXT,
    status TEXT NOT NULL DEFAULT 'ACTIVE'
        CHECK (status IN ('ACTIVE', 'ARCHIVED')),
    secret TEXT,
    source_system TEXT,
    updated_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE UNIQUE INDEX uq_items_norm ON testw.items (tenant_id, normalized_name);
CREATE TABLE testw.tags (
    tag_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    item_id TEXT NOT NULL REFERENCES testw.items(item_id),
    tag TEXT NOT NULL,
    source_system TEXT,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE testw.locked (tenant_id TEXT NOT NULL, x TEXT);
ALTER TABLE testw.items ENABLE ROW LEVEL SECURITY;
ALTER TABLE testw.items FORCE ROW LEVEL SECURITY;
ALTER TABLE testw.tags ENABLE ROW LEVEL SECURITY;
ALTER TABLE testw.tags FORCE ROW LEVEL SECURITY;
CREATE POLICY agent_data_write ON testw.items FOR ALL TO {GROUPS}
    USING (tenant_id = current_setting('app.current_tenant', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant', true));
CREATE POLICY agent_data_write ON testw.tags FOR ALL TO {GROUPS}
    USING (tenant_id = current_setting('app.current_tenant', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant', true));
GRANT USAGE ON SCHEMA testw TO {GROUPS};
GRANT SELECT (item_id, name, city, status) ON testw.items
    TO retriva_agent_data_write;
GRANT UPDATE (name, city, status) ON testw.items TO retriva_agent_data_write;
GRANT SELECT (item_id, normalized_name) ON testw.items
    TO retriva_agent_data_derive;
GRANT UPDATE (normalized_name) ON testw.items TO retriva_agent_data_derive;
GRANT SELECT (tag_id, item_id, tag) ON testw.tags TO retriva_agent_data_write;
GRANT INSERT (item_id, tag) ON testw.tags TO retriva_agent_data_write;
GRANT UPDATE (tag) ON testw.tags TO retriva_agent_data_write;
GRANT DELETE ON testw.tags TO retriva_agent_data_write;
GRANT SELECT (tag_id) ON testw.tags TO retriva_agent_data_derive;

CREATE TRIGGER items_prepare BEFORE INSERT OR UPDATE ON testw.items
    FOR EACH ROW EXECUTE FUNCTION data_access.prepare_written_row(
    '{{"id": "item_id", "prefix": "item", "pending": ["normalized_name"],
      "on_insert": {{"source_system": "RETRIVA_CHAT"}},
      "on_update": {{"updated_by": "@actor"}}}}');
CREATE TRIGGER items_capture AFTER INSERT OR UPDATE OR DELETE ON testw.items
    FOR EACH ROW EXECUTE FUNCTION data_access.capture_row_change();
CREATE TRIGGER tags_prepare BEFORE INSERT OR UPDATE ON testw.tags
    FOR EACH ROW EXECUTE FUNCTION data_access.prepare_written_row(
    '{{"id": "tag_id", "prefix": "tag",
      "on_insert": {{"source_system": "RETRIVA_CHAT",
                     "created_by": "@actor"}}}}');
CREATE TRIGGER tags_capture AFTER INSERT OR UPDATE OR DELETE ON testw.tags
    FOR EACH ROW EXECUTE FUNCTION data_access.capture_row_change();
"""


def _norm(row):
    return {"normalized_name": " ".join(
        str(row.get("name") or "").lower().split())}


def _col(name):
    return WritableColumn(name, "text", f"column {name}")


ITEMS = WritableTable(
    name="testw.items", module="testw", description="test items",
    key=("item_id",), statements=frozenset({"UPDATE"}),
    columns=tuple(_col(c) for c in ("item_id", "name", "city", "status",
                                    "normalized_name", "updated_by")),
    update_columns=("name", "city", "status"),
    derived=("normalized_name",), stamped=("updated_by",), volatile=(),
    derive=_norm)
TAGS = WritableTable(
    name="testw.tags", module="testw", description="test tags",
    key=("tag_id",), statements=frozenset({"INSERT", "UPDATE", "DELETE"}),
    columns=tuple(_col(c) for c in ("tag_id", "item_id", "tag",
                                    "source_system", "created_by",
                                    "created_at")),
    insert_columns=("item_id", "tag"), update_columns=("tag",),
    stamped=("source_system", "created_by"), volatile=("created_at",))
BROKEN = WritableTable(
    name="testw.locked", module="testw", description="no RLS",
    key=("x",), statements=frozenset({"DELETE"}),
    columns=(_col("x"),))

# Spec 060: a table keyed per organization with a derived column under a
# partial unique index, like business.organization_domains.
LINKS_SQL = f"""
CREATE TABLE testw.links (
    link_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    organization_id TEXT NOT NULL,
    url TEXT NOT NULL,
    normalized_url TEXT NOT NULL,
    valid_to TIMESTAMPTZ,
    source_system TEXT);
CREATE UNIQUE INDEX uq_links_active ON testw.links (tenant_id, normalized_url)
    WHERE valid_to IS NULL;
ALTER TABLE testw.links ENABLE ROW LEVEL SECURITY;
ALTER TABLE testw.links FORCE ROW LEVEL SECURITY;
CREATE POLICY agent_data_write ON testw.links FOR ALL TO {GROUPS}
    USING (tenant_id = current_setting('app.current_tenant', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant', true));
GRANT SELECT (link_id, organization_id, url, normalized_url, valid_to,
              source_system) ON testw.links TO retriva_agent_data_write;
GRANT INSERT (organization_id, url) ON testw.links
    TO retriva_agent_data_write;
GRANT SELECT (link_id, normalized_url) ON testw.links
    TO retriva_agent_data_derive;
GRANT UPDATE (normalized_url) ON testw.links TO retriva_agent_data_derive;
CREATE TRIGGER links_prepare BEFORE INSERT OR UPDATE ON testw.links
    FOR EACH ROW EXECUTE FUNCTION data_access.prepare_written_row(
    '{{"id": "link_id", "prefix": "lnk", "pending": ["normalized_url"],
      "on_insert": {{"source_system": "RETRIVA_CHAT"}}}}');
CREATE TRIGGER links_capture AFTER INSERT OR UPDATE OR DELETE ON testw.links
    FOR EACH ROW EXECUTE FUNCTION data_access.capture_row_change();
"""


def _norm_url(row):
    url = str(row.get("url") or "").strip().lower()
    url = url.split("://", 1)[-1].split("/", 1)[0]
    return {"normalized_url": url[4:] if url.startswith("www.") else url}


LINKS = WritableTable(
    name="testw.links", module="testw", description="test links",
    key=("link_id",), statements=frozenset({"INSERT"}),
    columns=tuple(_col(c) for c in ("link_id", "organization_id", "url",
                                    "normalized_url", "valid_to",
                                    "source_system")),
    insert_columns=("organization_id", "url"),
    derived=("normalized_url",), stamped=("source_system",), volatile=(),
    derive=_norm_url, read_view="testw.links")

EXTRA_GRANTS = """
GRANT SELECT (normalized_name, updated_by) ON testw.items
    TO retriva_agent_data_write;
GRANT SELECT (source_system, created_by, created_at) ON testw.tags
    TO retriva_agent_data_write;
"""


@pytest.fixture(scope="module")
def wdb(pg_platform_stack):
    base = pg_platform_stack.fresh_database(DB)
    settings = base.model_copy(update={
        "agent_writer_password": SecretStr("writer-test-pw")})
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
                cur.execute(EXTRA_GRANTS)
                cur.execute(LINKS_SQL)
    finally:
        mig.close()
    admin = pg_platform_stack.admin(DB)
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.executemany(
            "INSERT INTO testw.items (item_id, tenant_id, name, "
            "normalized_name, city, secret) VALUES (%s,%s,%s,%s,%s,%s)",
            [("item_1", T, "Alfa Srl", "alfa srl", "Roma", "s1"),
             ("item_2", T, "Beta Srl", "beta srl", "Roma", "s2"),
             ("item_3", T, "Gamma Srl", "gamma srl", "Milano", "s3"),
             ("item_9", T2, "Other Srl", "other srl", "Roma", "s9")])
        cur.executemany(
            "INSERT INTO testw.tags (tag_id, tenant_id, item_id, tag) "
            "VALUES (%s,%s,%s,%s)",
            [("tag_1", T, "item_1", "old"), ("tag_9", T2, "item_9", "x")])
        cur.executemany(
            "INSERT INTO testw.links (link_id, tenant_id, organization_id, "
            "url, normalized_url, valid_to) VALUES (%s,%s,%s,%s,%s,%s)",
            [("lnk_1", T, "org_a", "alfa.example", "alfa.example", None),
             ("lnk_2", T, "org_b", "old.example", "old.example",
              "2026-01-01T00:00:00Z"),
             ("lnk_9", T2, "org_z", "zeta.example", "zeta.example", None)])
    admin.close()
    return SimpleNamespace(settings=settings, stack=pg_platform_stack,
                           summary=summary)


@pytest.fixture
def svc(wdb):
    catalog.reset_writable_catalog_for_tests()
    view_catalog.reset_catalog_for_tests()
    view_catalog.set_validation_result({})
    catalog.register_writable_tables([ITEMS, TAGS, BROKEN])
    pending = {"rows": 0}
    service = WriteService(
        wdb.settings,
        limits=WriteLimits(statement_timeout_ms=2000, max_rows_per_item=3,
                           max_rows_per_change_set=5),
        can=default_role_checker(["data:WRITE"]),
        pending_rows=lambda tenant, session: pending["rows"])
    yield SimpleNamespace(service=service, db=wdb, pending=pending)
    catalog.reset_writable_catalog_for_tests()
    view_catalog.reset_catalog_for_tests()


def _rows(db, sql, params=()):
    conn = db.stack.admin(DB)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    finally:
        conn.close()


def _admin_exec(db, sql, params=()):
    conn = db.stack.admin(DB)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
    finally:
        conn.close()


def _preview(svc, sql, purpose="test change", principal="owner"):
    return svc.service.preview(sql=sql, purpose=purpose, core_tenant=T,
                               principal=principal, session_id="s1")


def _commit(svc, sql, digest, item="ci_1", committer="owner",
            purpose="test change"):
    return svc.service.commit(
        sql=sql, purpose=purpose, core_tenant=T, expected_digest=digest,
        item_id=item, change_set_id="cs_1", proposer="owner",
        committer=committer, preview_hash="h" * 64)


# -- roles and validation -------------------------------------------------------

def test_role_posture(svc):
    rows = dict((r[0], r[1:]) for r in _rows(
        svc.db,
        "SELECT rolname, rolcanlogin, rolsuper, rolbypassrls, rolinherit "
        "FROM pg_roles WHERE rolname IN ('retriva_agent_writer', "
        "'retriva_agent_data_write', 'retriva_agent_data_derive', "
        "'retriva_data_write_capture')"))
    assert rows["retriva_agent_writer"] == (True, False, False, False)
    for group in ("retriva_agent_data_write", "retriva_agent_data_derive",
                  "retriva_data_write_capture"):
        assert rows[group][:3] == (False, False, False)
    assert svc.db.summary["agent_writer"] in ("created", "updated")
    [(direct,)] = _rows(svc.db, "SELECT has_table_privilege("
                        "'retriva_agent_writer', 'testw.items', 'UPDATE')")
    assert direct is False   # NOINHERIT: only through SET ROLE


def test_writer_skipped_without_password(pg_platform_stack):
    settings = pg_platform_stack.settings
    conn = pg_bs._connect_admin(settings.connection_kwargs("admin"))
    try:
        assert pg_bs.provision_agent_writer(conn, settings) == "skipped"
    finally:
        conn.close()


def test_validation_excludes_a_table_without_forced_rls(svc):
    svc.service.ensure_validated()
    assert set(catalog.invalid_tables()) == {"testw.locked"}
    assert [t.name for t in catalog.valid_tables()] == ["testw.items",
                                                       "testw.tags"]


def test_validation_detects_an_extra_grant(svc):
    _admin_exec(svc.db, "GRANT UPDATE (secret) ON testw.items TO "
                "retriva_agent_data_write")
    try:
        catalog.reset_writable_catalog_for_tests()
        catalog.register_writable_tables([ITEMS])
        svc.service.ensure_validated()
        assert "extra: ['secret']" in catalog.invalid_tables()["testw.items"]
    finally:
        _admin_exec(svc.db, "REVOKE UPDATE (secret) ON testw.items FROM "
                    "retriva_agent_data_write")


# -- preview (A-1) --------------------------------------------------------------

def test_preview_shows_exact_rows_and_writes_nothing(svc):
    out = _preview(svc, "UPDATE testw.items SET city = 'Torino' "
                        "WHERE item_id IN ('item_1', 'item_2')")
    assert out["row_count"] == 2
    assert out["counts"] == {"testw.items": {"inserted": 0, "updated": 2,
                                             "deleted": 0}}
    by_key = {r["key"]["item_id"]: r for r in out["rows"]}
    cols = {c["column"]: c for c in by_key["item_1"]["columns"]}
    assert cols["city"] == {"column": "city", "before": "Roma",
                            "after": "Torino", "kind": "written"}
    assert cols["updated_by"]["after"] == "owner"   # stamped, shown
    assert cols["updated_by"]["kind"] == "stamped"      # Spec 064 R-1
    assert all(c["column"] != "secret" for r in out["rows"]
               for c in r["columns"])
    assert _rows(svc.db, "SELECT city FROM testw.items WHERE item_id IN "
                 "('item_1','item_2') ORDER BY 1") == [("Roma",), ("Roma",)]
    assert _rows(svc.db, "SELECT count(*) FROM "
                 "data_access.write_row_changes") == [(0,)]


def test_commit_applies_the_previewed_rows_and_audits(svc):
    sql = ("UPDATE testw.items SET city = 'Napoli' WHERE item_id = "
           "'item_3'")
    out = _preview(svc, sql)
    outcome, result = _commit(svc, sql, out["digest"], item="ci_a1",
                              committer="reviewer")
    assert outcome == "APPLIED" and result["row_count"] == 1
    assert _rows(svc.db, "SELECT city, updated_by FROM testw.items WHERE "
                 "item_id = 'item_3'") == [("Napoli", "reviewer")]
    [(write_id, committer, rows, tables)] = _rows(
        svc.db, "SELECT write_id, committer, row_count, tables FROM "
        "data_access.write_audit WHERE item_id = 'ci_a1'")
    assert (committer, rows, tables) == ("reviewer", 1, ["testw.items"])
    captured = _rows(svc.db, "SELECT operation, row_before->>'city', "
                     "row_after->>'city' FROM data_access.write_row_changes "
                     "WHERE write_id = %s", (write_id,))
    assert ("UPDATE", "Milano", "Napoli") in captured
    # Idempotent on the item id: a replay applies nothing again.
    again = _commit(svc, sql, out["digest"], item="ci_a1")
    assert again[0] == "APPLIED" and again[1]["replayed"] is True
    assert _rows(svc.db, "SELECT count(*) FROM data_access.write_audit "
                 "WHERE item_id = 'ci_a1'") == [(1,)]


# -- derivation and stamps (A-5) -------------------------------------------------

def test_derived_column_follows_its_source(svc):
    sql = "UPDATE testw.items SET name = 'Alfa  NUOVA' WHERE item_id = " \
          "'item_1'"
    out = _preview(svc, sql)
    cols = {c["column"]: c for c in out["rows"][0]["columns"]}
    assert cols["normalized_name"]["after"] == "alfa nuova"
    _commit(svc, sql, out["digest"], item="ci_a5")
    assert _rows(svc.db, "SELECT name, normalized_name FROM testw.items "
                 "WHERE item_id = 'item_1'") == [("Alfa  NUOVA",
                                                  "alfa nuova")]


def test_insert_gets_id_tenant_and_stamps(svc):
    sql = "INSERT INTO testw.tags (item_id, tag) VALUES ('item_2', 'vip')"
    out = _preview(svc, sql)
    row = out["rows"][0]
    assert row["operation"] == "INSERT"
    assert row["key"]["tag_id"].startswith("tag_")
    cols = {c["column"]: c["after"] for c in row["columns"]}
    assert cols["source_system"] == "RETRIVA_CHAT"
    assert cols["created_by"] == "owner"
    outcome, _ = _commit(svc, sql, out["digest"], item="ci_a5b",
                         committer="reviewer")
    assert outcome == "APPLIED"   # generated id and stamps not in digest
    assert _rows(svc.db, "SELECT tenant_id, created_by, source_system FROM "
                 "testw.tags WHERE tag = 'vip'") == [(T, "reviewer",
                                                      "RETRIVA_CHAT")]


def test_unique_violation_is_typed_and_writes_nothing(svc):
    with pytest.raises(DataAccessError) as info:
        _preview(svc, "UPDATE testw.items SET name = 'beta srl' "
                      "WHERE item_id = 'item_3'")
    assert info.value.code == "UNIQUE_VIOLATION"
    # Spec 060 R-4: the constraint and key are named; with no view for
    # the table, query_data is not advised.
    assert "uq_items_norm" in info.value.message
    assert "beta srl" in info.value.message
    assert "cannot read the existing row" in info.value.message
    assert "query_data" not in info.value.message
    assert info.value.conflict["constraint"] == "uq_items_norm"
    assert info.value.conflict["read_view"] is None


@pytest.fixture
def svc_links(svc):
    catalog.reset_writable_catalog_for_tests()
    catalog.register_writable_tables([ITEMS, TAGS, BROKEN, LINKS])
    yield svc


def test_conflict_with_the_same_organization_is_said(svc_links):
    with pytest.raises(DataAccessError) as info:
        _preview(svc_links, "INSERT INTO testw.links (organization_id, url) "
                 "VALUES ('org_a', 'https://www.Alfa.example/contatti')")
    err = info.value
    assert err.code == "UNIQUE_VIOLATION"
    assert err.conflict["constraint"] == "uq_links_active"
    assert err.conflict["existing_row"] == "SAME_ORGANIZATION"
    assert "org_a already has this value" in err.message
    assert "read testw.links" in err.message and "NOT EXISTS" in err.message
    assert err.to_dict()["conflict"]["read_view"] == "testw.links"
    assert _rows(svc_links.db, "SELECT count(*) FROM testw.links WHERE "
                 "tenant_id = %s", (T,)) == [(2,)]


def test_conflict_with_another_organization_is_said(svc_links):
    with pytest.raises(DataAccessError) as info:
        _preview(svc_links, "INSERT INTO testw.links (organization_id, url) "
                 "VALUES ('org_b', 'alfa.example')")
    assert info.value.conflict["existing_row"] == "OTHER_ORGANIZATION"
    assert "another organization already holds" in info.value.message


def test_a_historical_row_is_no_conflict(svc_links):
    out = _preview(svc_links, "INSERT INTO testw.links (organization_id, "
                   "url) VALUES ('org_b', 'old.example')")
    assert out["rows"][0]["operation"] == "INSERT"


def test_the_owner_lookup_stays_in_the_tenant(svc_links):
    # zeta.example exists only in the other tenant: no conflict here.
    out = _preview(svc_links, "INSERT INTO testw.links (organization_id, "
                   "url) VALUES ('org_a', 'zeta.example')")
    assert out["rows"][0]["operation"] == "INSERT"


# -- STALE (A-4) ------------------------------------------------------------------

def test_a_row_changed_after_preview_is_stale(svc):
    sql = "UPDATE testw.tags SET tag = 'new' WHERE tag_id = 'tag_1'"
    out = _preview(svc, sql)
    _admin_exec(svc.db, "UPDATE testw.tags SET tag = 'changed' WHERE "
                "tag_id = 'tag_1'")
    outcome, result = _commit(svc, sql, out["digest"], item="ci_a4")
    assert outcome == "STALE"
    assert _rows(svc.db, "SELECT tag FROM testw.tags WHERE tag_id = "
                 "'tag_1'") == [("changed",)]
    assert _rows(svc.db, "SELECT count(*) FROM data_access.write_audit "
                 "WHERE item_id = 'ci_a4'") == [(0,)]


# -- boundaries (A-2, A-3, A-6) ----------------------------------------------------

@pytest.mark.parametrize("sql,code", [
    ("UPDATE testw.items SET secret = 'x' WHERE item_id = 'item_1'",
     "COLUMN_NOT_WRITABLE"),
    ("UPDATE testw.items SET city = 'x'", "UNBOUNDED_WRITE"),
    ("DELETE FROM testw.items WHERE item_id = 'item_1'",
     "STATEMENT_NOT_ALLOWED"),
    ("UPDATE testw.locked SET x = 'y' WHERE true", "TABLE_NOT_WRITABLE"),
    ("UPDATE testw.items SET city = set_config('app.current_tenant', "
     "'tenant-b', true) WHERE item_id = 'item_1'", "FUNCTION_NOT_ALLOWED"),
    ("UPDATE testw.items SET city = 'x' WHERE item_id = 'item_1'; "
     "DELETE FROM testw.tags WHERE true", "NOT_A_WRITE"),
    ("DROP TABLE testw.items", "NOT_A_WRITE"),
])
def test_statements_refused_before_execution(svc, sql, code):
    with pytest.raises(DataAccessError) as info:
        _preview(svc, sql)
    assert info.value.code == code


def _as_write_group(db, sql, tenant=T):
    conn = psycopg2.connect(**db.settings.connection_kwargs("agent_writer"))
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('app.current_tenant', %s, true)",
                        (tenant,))
            cur.execute("SET LOCAL ROLE retriva_agent_data_write")
            cur.execute(sql)
            return cur.rowcount
    finally:
        conn.rollback()
        conn.close()


@pytest.mark.parametrize("sql", [
    "UPDATE testw.items SET secret = 'x' WHERE item_id = 'item_1'",
    "DELETE FROM testw.items WHERE item_id = 'item_1'",
    "UPDATE testw.items SET tenant_id = 'tenant-b' WHERE item_id = 'item_1'",
    "SELECT secret FROM testw.items",
    "INSERT INTO data_access.write_row_changes (tenant_id, write_id, "
    "table_name, operation) VALUES ('tenant-a', 'w_" + "0" * 32 + "', "
    "'x', 'INSERT')",
    "TRUNCATE testw.tags",
    "CREATE TABLE testw.evil (x int)",
])
def test_database_refuses_what_the_checks_refuse(svc, sql):
    with pytest.raises(psycopg2.Error):
        _as_write_group(svc.db, sql)


def test_other_tenant_rows_are_never_matched(svc):
    assert _as_write_group(svc.db, "UPDATE testw.items SET city = 'x' "
                           "WHERE item_id = 'item_9'") == 0
    with pytest.raises(DataAccessError) as info:
        _preview(svc, "UPDATE testw.items SET city = 'x' WHERE item_id = "
                      "'item_9'")
    assert info.value.code == "NO_ROWS_MATCHED"


def test_row_cap_per_change_set(svc):
    svc.pending["rows"] = 4
    with pytest.raises(DataAccessError) as info:
        _preview(svc, "UPDATE testw.items SET status = 'ACTIVE' WHERE "
                      "item_id IN ('item_1', 'item_2')")
    assert info.value.code == "TOO_MANY_ROWS"
    assert "per change set" in info.value.message


def test_row_cap_per_item(svc):
    _admin_exec(svc.db, "INSERT INTO testw.items (item_id, tenant_id, name, "
                "normalized_name) VALUES ('item_4', %s, 'D', 'd'), "
                "('item_5', %s, 'E', 'e')", (T, T))
    try:
        with pytest.raises(DataAccessError) as info:
            _preview(svc, "UPDATE testw.items SET status = 'ACTIVE' WHERE "
                          "item_id LIKE 'item_%'")
        assert info.value.code == "TOO_MANY_ROWS"
    finally:
        _admin_exec(svc.db, "DELETE FROM testw.items WHERE item_id IN "
                    "('item_4', 'item_5')")


def test_writes_outside_a_generic_write_are_not_captured(svc):
    _admin_exec(svc.db, "UPDATE testw.tags SET tag = 'plain' WHERE "
                "tag_id = 'tag_9'")
    assert _rows(svc.db, "SELECT count(*) FROM data_access.write_row_changes "
                 "WHERE table_name = 'testw.tags' AND row_after->>'tag' = "
                 "'plain'") == [(0,)]


# -- the operation (W-1, W-8) -------------------------------------------------------

def test_operation_prepare_and_apply(svc):
    op = build_operation(svc.service)
    assert op.declaration.destructive is True
    assert op.declaration.permission == "data:WRITE"
    sql = "DELETE FROM testw.tags WHERE tag = 'vip'"
    prepared = op.prepare({"sql": sql, "purpose": "remove the vip tag"},
                          PrepareContext(tenant_id=T, principal_id="owner",
                                         session_id="s1"))
    assert prepared.target_label == "1 rows in testw.tags"
    assert prepared.preview["rows"][0]["operation"] == "DELETE"
    shown = {c["column"] for c in prepared.preview["rows"][0]["columns"]}
    assert "tenant_id" not in shown and shown <= {c.name for c in
                                                  TAGS.columns}
    assert any("deletes 1 row" in w for w in prepared.warnings)
    item = SimpleNamespace(args={"sql": sql, "purpose": "remove the vip tag"},
                           preconditions=prepared.preconditions)
    ctx = CommitContext(tenant_id=T, change_set_id="cs_9", item_id="ci_op",
                        proposer_id="owner", committer_id="owner",
                        preview_hash="h" * 64, has_permission=lambda p: True)
    assert op.apply(item, ctx).outcome is ItemResult.APPLIED
    assert _rows(svc.db, "SELECT count(*) FROM testw.tags WHERE tag = "
                 "'vip'") == [(0,)]
    with pytest.raises(PreparationInvalid) as info:
        op.prepare({"sql": "DELETE FROM testw.tags", "purpose": "x"},
                   PrepareContext(tenant_id=T, principal_id="owner",
                                  session_id="s1"))
    assert str(info.value).startswith("UNBOUNDED_WRITE")
    denied = CommitContext(tenant_id=T, change_set_id="cs_9",
                           item_id="ci_op2", proposer_id="owner",
                           committer_id="guest", preview_hash="h" * 64,
                           has_permission=lambda p: False)
    assert op.apply(item, denied).outcome is ItemResult.DENIED


def test_registration_is_explicit_and_once():
    registry = OperationRegistry()
    assert OPERATION_ID not in registry
    assert register_write_operation(registry) is True
    assert register_write_operation(registry) is False
    assert OPERATION_ID in registry


# -- Spec 061: confirmation by sensitivity, conditional writes -------------------

@pytest.fixture
def svc_sens(wdb):
    from dataclasses import replace
    catalog.reset_writable_catalog_for_tests()
    view_catalog.reset_catalog_for_tests()
    view_catalog.set_validation_result({})
    catalog.register_writable_tables([
        replace(ITEMS, sensitive_columns=("name",)), TAGS])
    service = WriteService(
        wdb.settings,
        limits=WriteLimits(statement_timeout_ms=2000, max_rows_per_item=3,
                           max_rows_per_change_set=5, sensitive_rows=2),
        can=default_role_checker(["data:WRITE"]),
        pending_rows=lambda tenant, session: 0)
    yield SimpleNamespace(service=service, db=wdb)
    catalog.reset_writable_catalog_for_tests()
    view_catalog.reset_catalog_for_tests()


def _prepare(svc, sql):
    op = build_operation(svc.service)
    return op, op.prepare({"sql": sql, "purpose": "spec 061"},
                          PrepareContext(tenant_id=T, principal_id="owner",
                                         session_id="s1"))


def test_a_routine_update_needs_one_confirmation(svc_sens):
    _op, prepared = _prepare(
        svc_sens, "UPDATE testw.items SET city = 'Torino' "
        "WHERE item_id = 'item_1'")
    assert prepared.destructive is False
    assert prepared.preview["sensitivity"] == {"class": "ROUTINE",
                                               "reasons": []}


@pytest.mark.parametrize("sql,reason", [
    ("DELETE FROM testw.tags WHERE tag_id = 'tag_1'", "deletes 1 row"),
    ("UPDATE testw.items SET name = 'Alfa Spa' WHERE item_id = 'item_1'",
     "changes name of testw.items"),
    ("UPDATE testw.items SET city = 'Bari' WHERE item_id IN "
     "('item_1', 'item_2', 'item_3')", "changes 3 rows (more than 2)"),
])
def test_a_sensitive_item_asks_again_with_its_reason(svc_sens, sql, reason):
    _op, prepared = _prepare(svc_sens, sql)
    assert prepared.destructive is True
    sens = prepared.preview["sensitivity"]
    assert sens["class"] == "SENSITIVE"
    assert any(reason in r for r in sens["reasons"]), sens


def test_a_routine_item_that_became_sensitive_is_not_kept(svc_sens):
    sql = "UPDATE testw.items SET city = 'Torino' WHERE item_id = 'item_2'"
    op, prepared = _prepare(svc_sens, sql)
    assert prepared.destructive is False
    # The threshold drops after the preview: the same rows are now
    # sensitive, so the routine confirmation no longer covers them.
    svc_sens.service._limits = WriteLimits(
        statement_timeout_ms=2000, max_rows_per_item=3,
        max_rows_per_change_set=5, sensitive_rows=0)
    item = SimpleNamespace(args={"sql": sql, "purpose": "spec 061"},
                           preconditions=prepared.preconditions,
                           destructive=False)
    ctx = CommitContext(tenant_id=T, change_set_id="cs_61", item_id="ci_61",
                        proposer_id="owner", committer_id="owner",
                        preview_hash="h" * 64, has_permission=lambda p: True)
    assert op.apply(item, ctx).outcome is ItemResult.STALE
    assert _rows(svc_sens.db, "SELECT city FROM testw.items WHERE "
                 "item_id = 'item_2'") != [("Torino",)]


def test_a_write_fills_only_empty_values(svc):
    _admin_exec(svc.db, "UPDATE testw.items SET city = NULL "
                "WHERE item_id = 'item_3'")
    try:
        out = _preview(svc, "UPDATE testw.items SET city = 'Milano' WHERE "
                       "item_id IN ('item_1', 'item_3') "
                       "AND (city IS NULL OR city = '')")
        assert out["row_count"] == 1
        assert [r["key"] for r in out["rows"]] == [{"item_id": "item_3"}] \
            or "item_3" in json.dumps(out["rows"])
        assert "item_1" not in json.dumps(out["rows"])
    finally:
        _admin_exec(svc.db, "UPDATE testw.items SET city = 'Milano' "
                    "WHERE item_id = 'item_3'")


# -- Spec 063: a readable label per preview row -----------------------------------

@pytest.fixture
def svc_label(wdb):
    from dataclasses import replace
    catalog.reset_writable_catalog_for_tests()
    view_catalog.reset_catalog_for_tests()
    view_catalog.set_validation_result({})
    catalog.register_writable_tables([
        replace(ITEMS, label_column="name"),
        replace(TAGS, label_via=("item_id", "testw.items"))])
    service = WriteService(
        wdb.settings,
        limits=WriteLimits(statement_timeout_ms=2000, max_rows_per_item=3,
                           max_rows_per_change_set=5),
        can=default_role_checker(["data:WRITE"]),
        pending_rows=lambda tenant, session: 0)
    yield SimpleNamespace(service=service, db=wdb)
    catalog.reset_writable_catalog_for_tests()
    view_catalog.reset_catalog_for_tests()


def _name(db, item_id):
    return _rows(db, "SELECT name FROM testw.items WHERE item_id = %s",
                 (item_id,))[0][0]


def test_spec063_own_label_is_the_value_before_the_change(svc_label):
    out = svc_label.service.preview(
        sql="UPDATE testw.items SET name = 'Alfa Nuova' WHERE item_id = "
            "'item_1'", purpose="rename", core_tenant=T, principal="owner",
        session_id="s1")
    [row] = out["rows"]
    assert row["label"] == _name(svc_label.db, "item_1") != "Alfa Nuova"


@pytest.mark.parametrize("sql", [
    "UPDATE testw.tags SET tag = 'new' WHERE tag_id = 'tag_1'",
    "INSERT INTO testw.tags (item_id, tag) VALUES ('item_1', 'vip')",
    "DELETE FROM testw.tags WHERE tag_id = 'tag_1'",
])
def test_spec063_label_through_the_key_of_another_table(svc_label, sql):
    out = svc_label.service.preview(sql=sql, purpose="tags", core_tenant=T,
                                    principal="owner", session_id="s1")
    assert [r["label"] for r in out["rows"]] == [_name(svc_label.db,
                                                       "item_1")]


def test_spec063_no_declaration_no_label(svc):
    out = _preview(svc, "UPDATE testw.items SET city = 'Bari' WHERE "
                        "item_id = 'item_1'")
    assert [r["label"] for r in out["rows"]] == [None]
    assert out["rows"][0]["key"] == {"item_id": "item_1"}


def test_spec063_a_label_of_another_tenant_is_never_read(svc_label):
    # tag_9 belongs to tenant-b: the statement does not see it at all.
    with pytest.raises(Exception):
        svc_label.service.preview(
            sql="UPDATE testw.tags SET tag = 'x' WHERE tag_id = 'tag_9'",
            purpose="other", core_tenant=T, principal="owner",
            session_id="s1")


def test_spec063_label_declarations_are_checked():
    from dataclasses import replace
    with pytest.raises(ValueError):
        replace(ITEMS, label_column="nope")
    with pytest.raises(ValueError):
        replace(TAGS, label_via=("nope", "testw.items"))
    with pytest.raises(ValueError):
        replace(TAGS, label_via=("item_id", "not a table"))
