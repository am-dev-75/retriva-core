# SPDX-License-Identifier: Apache-2.0
"""Spec 056: the generic-write checks (§6.2), declarations (§5.1),
composition and digest (§6.4, W-4), readiness and the API with the
setting off and on (W-8).  No database."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("sqlglot")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from retriva.data_access import api as data_api  # noqa: E402
from retriva.data_access.errors import DataAccessError  # noqa: E402
from retriva.data_access.readiness import data_capabilities  # noqa: E402
from retriva.data_access.sqlcheck import check_write  # noqa: E402
from retriva.data_access.views import ViewColumn, ViewDeclaration  # noqa: E402
from retriva.data_access.write_service import (  # noqa: E402
    compose,
    digest_changes,
    preview_rows,
)
from retriva.data_access.writes import (  # noqa: E402
    WritableColumn,
    WritableTable,
)


def _col(name):
    return WritableColumn(name, "text", f"column {name}")


ORGS = WritableTable(
    name="biz.orgs", module="m", description="orgs", key=("org_id",),
    statements=frozenset({"UPDATE"}),
    columns=tuple(_col(c) for c in ("org_id", "city", "name", "norm",
                                    "updated_at", "updated_by")),
    update_columns=("city", "name"), derived=("norm",),
    stamped=("updated_by",), volatile=("updated_at",),
    derive=lambda row: {"norm": (row.get("name") or "").lower()})
ROLES = WritableTable(
    name="biz.roles", module="m", description="roles", key=("role_id",),
    statements=frozenset({"INSERT", "UPDATE", "DELETE"}),
    columns=tuple(_col(c) for c in ("role_id", "org_id", "role",
                                    "created_at")),
    insert_columns=("org_id", "role"), update_columns=("role",),
    volatile=("created_at",))
WRITABLE = {"biz.orgs": ORGS, "biz.roles": ROLES}
VIEW = ViewDeclaration(
    name="mm.orgs", sql_schema="views_mm", sql_view="orgs", description="v",
    columns=(ViewColumn("org_id", "text", "id"),), module="mm")


def _check(sql):
    return check_write(sql, writable=WRITABLE, permitted={"mm.orgs": VIEW},
                       not_permitted={})


def test_view_names_are_rewritten_and_the_target_kept():
    out = _check("UPDATE biz.orgs SET city = 'Roma' WHERE org_id IN "
                 "(SELECT org_id FROM mm.orgs)")
    assert out.statement == "UPDATE" and out.table == "biz.orgs"
    assert out.columns == ("city",) and out.views == ("mm.orgs",)
    assert "views_mm.orgs" in out.sql and "UPDATE biz.orgs" in out.sql


@pytest.mark.parametrize("sql,code", [
    ("", "SYNTAX_ERROR"),
    ("SELECT 1", "NOT_A_WRITE"),
    ("UPDATE biz.orgs SET city='a' WHERE org_id='x'; SELECT 1",
     "NOT_A_WRITE"),
    ("UPDATE biz.orgs SET norm = 'x' WHERE org_id = 'a'",
     "COLUMN_NOT_WRITABLE"),
    ("UPDATE biz.orgs SET city = 'x'", "UNBOUNDED_WRITE"),
    ("DELETE FROM biz.orgs WHERE org_id = 'a'", "STATEMENT_NOT_ALLOWED"),
    ("INSERT INTO biz.roles VALUES ('a', 'b')", "COLUMN_NOT_WRITABLE"),
    ("INSERT INTO biz.roles (role_id, role) VALUES ('a', 'b')",
     "COLUMN_NOT_WRITABLE"),
    ("INSERT INTO biz.roles (org_id, role) VALUES ('a', 'b') "
     "ON CONFLICT DO NOTHING", "STATEMENT_NOT_ALLOWED"),
    ("DELETE FROM biz.roles WHERE role_id = 'r' RETURNING *",
     "STATEMENT_NOT_ALLOWED"),
    ("WITH d AS (DELETE FROM biz.roles RETURNING *) "
     "UPDATE biz.orgs SET city = 'x' WHERE true", "STATEMENT_NOT_ALLOWED"),
    ("UPDATE biz.orgs SET city = set_config('app.current_tenant', 'b', "
     "true) WHERE org_id = 'a'", "FUNCTION_NOT_ALLOWED"),
    ("UPDATE biz.orgs SET city = current_setting('app.current_tenant') "
     "WHERE org_id = 'a'", "FUNCTION_NOT_ALLOWED"),
    ("DELETE FROM biz.secrets WHERE true", "TABLE_NOT_WRITABLE"),
    ("UPDATE biz.orgs SET city = 'x' WHERE org_id IN (SELECT org_id FROM "
     "biz.secrets)", "UNKNOWN_VIEW"),
    ("TRUNCATE biz.roles", "NOT_A_WRITE"),
    ("DROP TABLE biz.roles", "NOT_A_WRITE"),
])
def test_refused_statements(sql, code):
    with pytest.raises(DataAccessError) as info:
        _check(sql)
    assert info.value.code == code


def test_declaration_rules():
    with pytest.raises(ValueError, match="derived"):
        WritableTable(name="biz.x", module="m", description="d",
                      key=("id",), statements=frozenset({"UPDATE"}),
                      columns=(_col("id"), _col("n")),
                      update_columns=("n",), derived=("n",),
                      derive=lambda r: {})
    with pytest.raises(ValueError, match="hook"):
        WritableTable(name="biz.x", module="m", description="d",
                      key=("id",), statements=frozenset({"UPDATE"}),
                      columns=(_col("id"), _col("n"), _col("v")),
                      update_columns=("n",), derived=("v",))
    with pytest.raises(ValueError, match="business table"):
        WritableTable(name="data_access.write_audit", module="m",
                      description="d", key=("id",),
                      statements=frozenset({"DELETE"}),
                      columns=(_col("id"),))


def _raw(table, op, before, after):
    return {"table_name": table, "operation": op, "row_before": before,
            "row_after": after}


def test_compose_merges_derivation_and_drops_insert_then_delete():
    raw = [
        _raw("biz.orgs", "UPDATE", {"org_id": "o1", "name": "A", "norm": "a"},
             {"org_id": "o1", "name": "B", "norm": "a"}),
        _raw("biz.orgs", "UPDATE", {"org_id": "o1", "name": "B", "norm": "a"},
             {"org_id": "o1", "name": "B", "norm": "b"}),
        _raw("biz.roles", "INSERT", None, {"role_id": "r1", "role": "X"}),
        _raw("biz.roles", "DELETE", {"role_id": "r1", "role": "X"}, None),
    ]
    raw[0]["row_before"]["internal"] = "hidden"
    raw[1]["row_after"]["tenant_id"] = "t"
    out = compose(raw, WRITABLE)
    assert out == [{"table": "biz.orgs", "operation": "UPDATE",
                    "before": {"org_id": "o1", "name": "A", "norm": "a"},
                    "after": {"org_id": "o1", "name": "B", "norm": "b"}}]


def test_digest_ignores_generated_ids_timestamps_and_stamps():
    first = [{"table": "biz.roles", "operation": "INSERT", "before": None,
              "after": {"role_id": "r_1", "role": "X",
                        "created_at": "2026-12-13T10:00:00"}},
             {"table": "biz.orgs", "operation": "UPDATE",
              "before": {"org_id": "o1", "city": "A", "updated_by": "p",
                         "updated_at": "t1"},
              "after": {"org_id": "o1", "city": "B", "updated_by": "p",
                        "updated_at": "t2"}}]
    second = [{"table": "biz.orgs", "operation": "UPDATE",
               "before": {"org_id": "o1", "city": "A", "updated_by": "p",
                          "updated_at": "t1"},
               "after": {"org_id": "o1", "city": "B", "updated_by": "c",
                         "updated_at": "t9"}},
              {"table": "biz.roles", "operation": "INSERT", "before": None,
               "after": {"role_id": "r_2", "role": "X",
                         "created_at": "2026-12-13T10:05:00"}}]
    cols = {"biz.roles": ("role",)}
    assert digest_changes(first, WRITABLE, cols) == digest_changes(
        second, WRITABLE, cols)
    changed = [dict(second[0], after=dict(second[0]["after"], city="C")),
               second[1]]
    assert digest_changes(changed, WRITABLE, cols) != digest_changes(
        first, WRITABLE, cols)
    other_role = [first[0] | {"after": dict(first[0]["after"],
                                            role="Y")}, first[1]]
    assert digest_changes(other_role, WRITABLE, cols) != digest_changes(
        first, WRITABLE, cols)


def test_preview_rows_show_changed_columns_only():
    rows = preview_rows([{"table": "biz.orgs", "operation": "UPDATE",
                          "before": {"org_id": "o1", "city": "A",
                                     "name": "N", "updated_at": "t1"},
                          "after": {"org_id": "o1", "city": "B",
                                    "name": "N", "updated_at": "t2"}}],
                        WRITABLE)
    assert rows == [{"table": "biz.orgs", "operation": "UPDATE",
                     "key": {"org_id": "o1"},
                     "columns": [{"column": "city", "before": "A",
                                  "after": "B", "kind": "written"}],
                     "label": None}]          # Spec 063: none declared


def test_readiness_unchanged_when_off_and_reported_when_on(monkeypatch):
    off = SimpleNamespace(data_query_enabled=False, workspace_enabled=False,
                          workspace_runner_url="", data_write_enabled=False)
    assert "data_write" not in data_capabilities(off)
    from retriva.data_access import write_service as ws
    monkeypatch.setattr(ws, "get_write_service", lambda: SimpleNamespace(
        status=lambda: {"writer_configured": True, "validated": True,
                        "valid_tables": 7, "invalid_tables": {}}))
    on = SimpleNamespace(data_query_enabled=False, workspace_enabled=False,
                         workspace_runner_url="", data_write_enabled=True)
    out = data_capabilities(on)
    assert out["data_write"] == "enabled"
    assert out["valid_writable_tables"] == 7


def _client(monkeypatch, writes: bool):
    from retriva.config import settings
    monkeypatch.setattr(settings, "data_query_enabled", True)
    monkeypatch.setattr(settings, "data_write_enabled", writes)
    monkeypatch.setattr(data_api, "get_query_service",
                        lambda: SimpleNamespace(
                            list_views=lambda p: {"catalog_digest": "d",
                                                  "views": []},
                            describe_view=lambda p, n: {"name": n}))
    from retriva.data_access import write_service as ws
    monkeypatch.setattr(ws, "get_write_service", lambda: SimpleNamespace(
        list_tables=lambda p: [ROLES.detail()]))
    app = FastAPI()
    app.include_router(data_api.router)
    return TestClient(app)


def test_api_lists_writable_tables_only_when_enabled(monkeypatch):
    headers = {"X-Retriva-User": "owner"}
    off = _client(monkeypatch, False).get("/api/v2/data/views",
                                          headers=headers).json()
    assert off == {"catalog_digest": "d", "views": []}
    client = _client(monkeypatch, True)
    on = client.get("/api/v2/data/views", headers=headers).json()
    assert on["writable_tables"] == [{"name": "biz.roles",
                                      "description": "roles",
                                      "statements": ["DELETE", "INSERT",
                                                     "UPDATE"]}]
    detail = client.get("/api/v2/data/views/biz.roles",
                        headers=headers).json()
    assert detail["writable"] is True
    assert detail["insert_columns"] == ["org_id", "role"]
    assert "role_id" in detail["set_by_retriva"]


# -- Spec 061 ---------------------------------------------------------------------

def test_item_class_may_lower_only_a_destructive_declaration():
    from retriva.change_sets.service import _item_destructive
    assert _item_destructive(True, None) is True
    assert _item_destructive(True, False) is False
    assert _item_destructive(False, True) is True
    assert _item_destructive(False, False) is False
    assert _item_destructive(False, None) is False


def test_sensitivity_reasons():
    from retriva.data_access.write_service import sensitivity
    from retriva.data_access.writes import WritableColumn, WritableTable
    org = WritableTable(
        name="biz.orgs", module="biz", description="orgs", key=("id",),
        statements=frozenset({"UPDATE"}),
        columns=(WritableColumn("id", "text", "id"),
                 WritableColumn("name", "text", "name"),
                 WritableColumn("city", "text", "city")),
        update_columns=("name", "city"), sensitive_columns=("name",))
    ids = WritableTable(
        name="biz.ids", module="biz", description="ids", key=("id",),
        statements=frozenset({"INSERT"}),
        columns=(WritableColumn("id", "text", "id"),
                 WritableColumn("v", "text", "v")),
        insert_columns=("v",), always_sensitive=True)
    tables = {"biz.orgs": org, "biz.ids": ids}

    def upd(col, a, b):
        return {"table": "biz.orgs", "operation": "UPDATE",
                "before": {"id": "1", col: a}, "after": {"id": "1", col: b}}
    assert sensitivity([upd("city", None, "Roma")], tables, 50) == []
    assert sensitivity([upd("name", "A", "B")], tables, 50) == [
        "changes name of biz.orgs"]
    assert sensitivity([{"table": "biz.ids", "operation": "INSERT",
                         "before": None, "after": {"v": "x"}}],
                       tables, 50) == ["changes biz.ids"]
    assert sensitivity([upd("city", None, "Roma")] * 3, tables, 2)[-1] == \
        "changes 3 rows (more than 2)"
    with pytest.raises(ValueError):
        WritableTable(name="biz.x", module="biz", description="x",
                      key=("id",), statements=frozenset({"UPDATE"}),
                      columns=(WritableColumn("id", "text", "id"),),
                      sensitive_columns=("nope",))


def test_capabilities_say_what_the_caller_may_do(monkeypatch):
    from fastapi.testclient import TestClient
    from retriva.config import settings
    from retriva.data_access import api as data_api
    monkeypatch.setattr(settings, "data_query_enabled", True)
    monkeypatch.setattr(settings, "data_write_enabled", True)
    monkeypatch.setattr(settings, "change_sets_enabled", True)

    class Q:
        def __init__(self, granted):
            self.granted = granted

        def has_permission(self, principal, permission):
            return permission in self.granted
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(data_api.router)
    client = TestClient(app)
    monkeypatch.setattr(data_api, "get_query_service",
                        lambda: Q({"data:READ_ALL", "data:WRITE"}))
    body = client.get("/api/v2/data/capabilities",
                      headers={"X-Retriva-User": "owner"}).json()
    assert body == {"read_all": True, "write": True, "change_sets": True}
    monkeypatch.setattr(data_api, "get_query_service", lambda: Q(set()))
    body = client.get("/api/v2/data/capabilities",
                      headers={"X-Retriva-User": "guest"}).json()
    assert body == {"read_all": False, "write": False, "change_sets": True}
    assert client.get("/api/v2/data/capabilities").status_code == 401


def test_full_read_views_need_read_all():
    from retriva.change_sets.service import default_role_checker
    from retriva.data_access import views as view_catalog
    from retriva.data_access.service import QueryLimits, QueryService
    from retriva.data_access.views import ViewColumn, ViewDeclaration
    view_catalog.reset_catalog_for_tests()
    try:
        view_catalog.register_views([
            ViewDeclaration(
                name="biz.orgs", sql_schema="views_full", sql_view="biz__orgs",
                description="every column", columns=(
                    ViewColumn("id", "text", "id"),
                    ViewColumn("city", "text", "city")),
                read_permission="data:READ_ALL"),
            ViewDeclaration(
                name="crm.orgs", sql_schema="views_crm", sql_view="orgs",
                description="minimized", columns=(
                    ViewColumn("id", "text", "id"),),
                read_permission="crm:data.read")])
        view_catalog.set_validation_result({})

        def split(granted):
            svc = QueryService(None, limits=QueryLimits(),
                               can=default_role_checker(granted))
            permitted, refused = svc._split("p")
            return sorted(permitted), sorted(refused)
        assert split(["crm:data.read"]) == (["crm.orgs"], ["biz.orgs"])
        assert split(["*"]) == (["biz.orgs", "crm.orgs"], [])
    finally:
        view_catalog.reset_catalog_for_tests()


def test_spec063_unchanged_values_of_changed_columns_are_kept():
    from retriva.data_access import write_service as ws
    rows = ws.preview_rows([
        {"table": "biz.orgs", "operation": "UPDATE",
         "before": {"org_id": "o1", "city": None, "region": "R"},
         "after": {"org_id": "o1", "city": "C", "region": "R"}},
        {"table": "biz.orgs", "operation": "UPDATE",
         "before": {"org_id": "o2", "city": "X", "region": None},
         "after": {"org_id": "o2", "city": "X", "region": "S"}},
    ], WRITABLE)
    assert rows[0]["columns"] == [
        {"column": "city", "before": None, "after": "C", "kind": "written"},
        {"column": "region", "before": "R", "after": "R", "changed": False,
         "kind": "other"}]
    assert rows[1]["columns"] == [
        {"column": "city", "before": "X", "after": "X", "changed": False,
         "kind": "written"},
        {"column": "region", "before": None, "after": "S", "kind": "other"}]


def test_spec064_each_column_carries_its_declared_kind():
    from retriva.data_access import write_service as ws
    rows = ws.preview_rows([
        {"table": "biz.roles", "operation": "INSERT", "before": None,
         "after": {"role_id": "r1", "org_id": "o1", "role": "LEAD",
                   "created_at": "t"}},
        {"table": "biz.orgs", "operation": "UPDATE",
         "before": {"org_id": "o1", "name": "A", "norm": "a",
                    "updated_by": "x", "updated_at": "t1"},
         "after": {"org_id": "o1", "name": "B", "norm": "b",
                   "updated_by": "y", "updated_at": "t2"}},
        {"table": "biz.unknown", "operation": "UPDATE",
         "before": {"c": 1}, "after": {"c": 2}},
    ], WRITABLE)
    kinds = [{c["column"]: c["kind"] for c in r["columns"]} for r in rows]
    assert kinds[0]["role_id"] == "key" and kinds[0]["org_id"] == "written"
    assert kinds[1] == {"name": "written", "norm": "derived",
                        "updated_by": "stamped"}      # volatile left out
    assert kinds[2] == {"c": "other"}

