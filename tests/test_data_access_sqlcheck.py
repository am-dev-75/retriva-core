# SPDX-License-Identifier: Apache-2.0
"""Spec 053 §6.2: the structure checks of assistant-written queries
(acceptance A-4, A-6, A-7, A-12 at the parser level; the database-level
halves of A-4/A-6 are in test_data_access_postgres.py)."""

from __future__ import annotations

import pytest

pytest.importorskip("sqlglot")

from retriva.data_access.errors import DataAccessError  # noqa: E402
from retriva.data_access.sqlcheck import check_query  # noqa: E402
from retriva.data_access.views import (  # noqa: E402
    ViewColumn,
    ViewDeclaration,
)


def _view(name, sql_view=None, perm="crm:data.read"):
    return ViewDeclaration(
        name=name, sql_schema="views_crm",
        sql_view=sql_view or name.split(".")[1],
        description="test view",
        columns=(ViewColumn("tenant_id", "text", "tenant"),
                 ViewColumn("vat_id", "text", "VAT"),
                 ViewColumn("legal_name", "text", "name"),
                 ViewColumn("import_batch_id", "text", "batch")),
        read_permission=perm)


ROWS = _view("crm.import_rows")
BATCHES = _view("crm.import_batches")
SECRET = _view("crm.secret_things")
PERMITTED = {v.name: v for v in (ROWS, BATCHES)}
REFUSED = {SECRET.name: SECRET}


def check(sql, limit=201):
    return check_query(sql, permitted=PERMITTED, not_permitted=REFUSED,
                       row_limit=limit)


def code_of(sql):
    with pytest.raises(DataAccessError) as info:
        check(sql)
    return info.value.code


# -- accepted queries ------------------------------------------------------------

def test_simple_select_is_rewritten_and_limited():
    out = check("select vat_id, count(*) from crm.import_rows "
                "group by vat_id having count(*) > 1")
    assert out.views == ("crm.import_rows",)
    assert "views_crm.import_rows AS import_rows" in out.sql
    assert out.sql.startswith("SELECT * FROM (")
    assert out.sql.endswith(") AS q LIMIT 201")
    assert "crm.import_rows" not in out.sql.replace("views_crm.", "")


def test_join_cte_union_and_aliases():
    out = check(
        "with dup as (select vat_id from crm.import_rows group by 1 "
        "having count(*) > 1) "
        "select r.legal_name, b.import_batch_id from crm.import_rows r "
        "join dup on dup.vat_id = r.vat_id "
        "join crm.import_batches b on b.import_batch_id = r.import_batch_id "
        "union all select legal_name, import_batch_id from crm.import_rows")
    assert set(out.views) == {"crm.import_rows", "crm.import_batches"}
    assert "views_crm.import_batches AS b" in out.sql


def test_sql_view_name_may_differ_from_catalog_name():
    permitted = {"crm.rows": _view("crm.rows", sql_view="import_rows_v1")}
    out = check_query("select rows.vat_id from crm.rows", permitted=permitted,
                      not_permitted={}, row_limit=5)
    assert "views_crm.import_rows_v1 AS rows" in out.sql


def test_standard_and_allowed_functions_pass():
    check("select upper(vat_id), lower(legal_name), coalesce(vat_id, ''), "
          "string_agg(legal_name, ', ' order by legal_name), "
          "regexp_replace(vat_id, '[^0-9]', '', 'g'), length(vat_id), "
          "split_part(vat_id, 'T', 2), btrim(legal_name), "
          "date_trunc('day', now()), count(distinct vat_id) "
          "from crm.import_rows group by legal_name, vat_id")


# -- A-4: not a SELECT ------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "insert into crm.import_rows (vat_id) values ('x')",
    "update crm.import_rows set vat_id = 'x'",
    "delete from crm.import_rows",
    "truncate crm.import_rows",
    "drop view crm.import_rows",
    "create table x as select * from crm.import_rows",
    "select * into newtable from crm.import_rows",
    "select * from crm.import_rows for update",
    "select 1 from crm.import_rows; select 2 from crm.import_rows",
    "with x as (delete from crm.import_rows returning *) select * from x",
    "set app.current_tenant = 'other'",
    "copy crm.import_rows to stdout",
    "merge into crm.import_rows t using crm.import_batches b "
    "on t.vat_id = b.vat_id when matched then delete",
])
def test_writes_and_non_selects_are_refused(sql):
    assert code_of(sql) in ("NOT_A_SELECT", "SYNTAX_ERROR")


# -- A-6: only catalog views ------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "select * from business.organizations",
    "select * from imports.import_rows",
    "select * from pg_roles",
    "select * from information_schema.tables",
    "select * from pg_catalog.pg_class",
    "select * from views_crm.import_rows",
    "select * from import_rows",
    "select * from retriva.crm.import_rows",
])
def test_non_catalog_relations_are_refused(sql):
    assert code_of(sql) == "UNKNOWN_VIEW"


def test_unknown_view_suggests_close_names():
    with pytest.raises(DataAccessError) as info:
        check("select * from crm.import_row")
    assert info.value.code == "UNKNOWN_VIEW"
    assert "crm.import_rows" in info.value.suggestions


def test_unqualified_name_suggests_the_catalog_name():
    with pytest.raises(DataAccessError) as info:
        check("select * from import_rows")
    assert "crm.import_rows" in info.value.suggestions


def test_a_query_must_read_a_catalog_view():
    assert code_of("select 1") == "UNKNOWN_VIEW"


# -- A-13 (parser half): permissions ------------------------------------------------

def test_view_not_permitted():
    with pytest.raises(DataAccessError) as info:
        check("select * from crm.secret_things")
    assert info.value.code == "VIEW_NOT_PERMITTED"
    assert "crm.secret_things" in info.value.message


# -- A-7: functions -----------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "select set_config('app.current_tenant', 'other', true) "
    "from crm.import_rows",
    "select pg_catalog.set_config('app.current_tenant', 'x', true) "
    "from crm.import_rows",
    'select "set_config"(\'app.current_tenant\', \'x\', true) '
    "from crm.import_rows",
    "select SET_CONFIG('app.current_tenant', 'x', true) from crm.import_rows",
    "select * from crm.import_rows where 1 = "
    "(select length(set_config('app.current_tenant', 'x', true)))",
    "select current_setting('app.current_tenant') from crm.import_rows",
    "select pg_sleep(10) from crm.import_rows",
    "select * from crm.import_rows, lateral pg_catalog.pg_sleep(1)",
    "select pg_read_file('/etc/passwd') from crm.import_rows",
    "select dblink('host=x', 'select 1') from crm.import_rows",
    "select lo_import('/etc/passwd') from crm.import_rows",
    "select query_to_xml('select * from business.organizations', true, "
    "true, '') from crm.import_rows",
    "select nextval('s') from crm.import_rows",
    "select current_user from crm.import_rows",
    "select some_unknown_function(vat_id) from crm.import_rows",
])
def test_unsafe_functions_are_refused(sql):
    assert code_of(sql) == "FUNCTION_NOT_ALLOWED"


# -- A-12: errors are typed and actionable -------------------------------------------

def test_syntax_error_has_position_and_message():
    with pytest.raises(DataAccessError) as info:
        check("select from from crm.import_rows where")
    assert info.value.code == "SYNTAX_ERROR"
    assert info.value.message


def test_empty_and_overlong_queries():
    assert code_of("   ") == "SYNTAX_ERROR"
    assert code_of("select 1 from crm.import_rows where vat_id = '"
                   + "x" * 21000 + "'") == "SYNTAX_ERROR"


def test_error_dict_shape():
    with pytest.raises(DataAccessError) as info:
        check("select * from crm.import_row")
    body = info.value.to_dict()
    assert body["error_code"] == "UNKNOWN_VIEW"
    assert body["suggestions"]
    assert info.value.http_status == 400
