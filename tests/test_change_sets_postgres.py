# SPDX-License-Identifier: Apache-2.0
"""Spec 052 Phase 1 (§6; acceptance B): the PostgreSQL change-set store on
a real scratch cluster: migration, forced RLS, grants, the full
propose/commit flow, the concurrent-commit guard and privileged expiry."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

psycopg2 = pytest.importorskip("psycopg2")

from retriva.change_sets.domain import SetStatus  # noqa: E402
from retriva.change_sets.operations import (  # noqa: E402
    ItemResult,
    Operation,
    OperationRegistry,
)
from retriva.change_sets.postgres import PostgresChangeSetStore  # noqa: E402
from retriva.change_sets.service import (  # noqa: E402
    ChangeSetNotFound,
    ChangeSetService,
    default_role_checker,
)
from retriva.infrastructure.postgres.migrations import (  # noqa: E402
    load_provider_registry,
    upgrade as framework_upgrade,
)

from test_change_sets import DemoModule, decl  # noqa: E402

DB = "retriva_pg_test_change_sets"
T, T2, S = "tenant-a", "tenant-b", "sess-pg"


@pytest.fixture(scope="module")
def cs_db(pg_platform_stack):
    settings = pg_platform_stack.fresh_database(DB)
    registry = load_provider_registry("")
    from retriva.change_sets.migrations import change_sets_provider
    registry.register_core_stream(change_sets_provider())
    result = framework_upgrade(registry, settings)
    applied = result["core.change_sets"][0]["applied"]
    assert [a["version"] for a in applied] == [1]
    return SimpleNamespace(settings=settings, stack=pg_platform_stack,
                           registry=registry)


@pytest.fixture
def env(cs_db):
    now = [datetime.now(timezone.utc)]
    module = DemoModule()
    registry = OperationRegistry()
    registry.register(Operation(decl(), module.prepare, module.apply))
    store = PostgresChangeSetStore(cs_db.settings)
    service = ChangeSetService(store, registry, default_role_checker(),
                               clock=lambda: now[0])
    return SimpleNamespace(module=module, service=service, store=store,
                           now=now, db=cs_db)


def _propose(env, key="acme", session=S, tenant=T):
    return env.service.propose(tenant_id=tenant, session_id=session,
                               principal_id="alice",
                               operation_id="demo.set_value",
                               args={"key": key, "value": "new.example"})


def test_upgrade_is_idempotent(cs_db):
    result = framework_upgrade(cs_db.registry, cs_db.settings)
    assert result["core.change_sets"][0]["applied"] == []


def test_full_flow_on_postgres(env):
    out = _propose(env, session="sess-flow")
    cs = env.service.current(T, "sess-flow")
    assert cs.items[0].preview["after"] == "new.example"
    assert cs.items[0].args == {"key": "acme", "value": "new.example"}
    done = env.service.commit(
        tenant_id=T, change_set_id=cs.change_set_id, committer_id="alice",
        preview_hash_seen=env.service.preview_hash_of(cs))
    assert done.status is SetStatus.COMMITTED
    assert done.items[0].result is ItemResult.APPLIED
    assert done.last_commit_hash == env.service.preview_hash_of(cs)
    assert out.change_set.change_set_id == cs.change_set_id


def test_rls_isolates_tenants(env):
    cs = _propose(env, session="sess-rls").change_set
    with pytest.raises(ChangeSetNotFound):
        env.service.get(T2, cs.change_set_id)
    assert env.service.current(T2, "sess-rls") is None
    assert all(c.tenant_id == T for c in env.service.list_sets(T))
    assert env.service.list_sets(T2) == [] or all(
        c.tenant_id == T2 for c in env.service.list_sets(T2))


def test_list_filters_by_conversation(env):
    """Spec 065 revision 1."""
    cs = _propose(env, session="sess-list-a").change_set
    _propose(env, session="sess-list-b")
    only = env.service.list_sets(T, 10, "sess-list-a")
    assert [c.change_set_id for c in only] == [cs.change_set_id]


def test_missing_tenant_context_fails_closed(env):
    from retriva.infrastructure.postgres.tenant import TenantContextMissing
    with pytest.raises(TenantContextMissing):
        env.store.get("", "cs_" + "0" * 32)


def test_runtime_grants(env):
    conn = env.db.stack.admin(DB)
    try:
        with conn.cursor() as cur:
            def has(priv, table):
                cur.execute("SELECT has_table_privilege('retriva_core', %s, %s)",
                            (table, priv))
                return cur.fetchone()[0]
            assert has("SELECT", "change_sets.sets")
            assert has("UPDATE", "change_sets.sets")
            assert not has("DELETE", "change_sets.sets")
            assert has("DELETE", "change_sets.items")
            cur.execute("SELECT relforcerowsecurity FROM pg_class "
                        "WHERE oid = 'change_sets.sets'::regclass")
            assert cur.fetchone()[0] is True
    finally:
        conn.close()


def test_one_live_set_per_session(env):
    first = _propose(env, session="sess-one").change_set
    second = _propose(env, key="beta", session="sess-one").change_set
    assert first.change_set_id == second.change_set_id
    assert len(env.service.current(T, "sess-one").items) == 2


def test_concurrent_commit_guard(env):
    cs = _propose(env, session="sess-race").change_set
    assert env.store.transition(T, cs.change_set_id, SetStatus.OPEN,
                                SetStatus.COMMITTING) is True
    # A second committer loses the guarded transition.
    assert env.store.transition(T, cs.change_set_id, SetStatus.OPEN,
                                SetStatus.COMMITTING) is False
    assert env.store.transition(T, cs.change_set_id, SetStatus.COMMITTING,
                                SetStatus.OPEN) is True


def test_remove_item_and_discard(env):
    out = _propose(env, session="sess-rm")
    cs = env.service.remove_item(T, out.change_set.change_set_id,
                                 out.item.item_id)
    assert cs.items == []
    cs = env.service.discard(T, cs.change_set_id)
    assert cs.status is SetStatus.DISCARDED


def test_privileged_expiry_across_tenants(env):
    a = _propose(env, session="sess-exp-a").change_set
    b = _propose(env, session="sess-exp-b", tenant=T2).change_set
    env.now[0] += timedelta(hours=25)
    assert env.service.expire_due() >= 2
    assert env.store.get(T, a.change_set_id).status is SetStatus.EXPIRED
    assert env.store.get(T2, b.change_set_id).status is SetStatus.EXPIRED


def test_expire_command_prints_a_count_only(env, capsys):
    from retriva.change_sets.__main__ import main
    _propose(env, session="sess-cli")
    # The command uses the real clock; this set expires 24 h from now.
    assert main(["expire"], store=env.store) == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith('{"expired": ') and "acme" not in out


def test_expire_schedule_repeats_and_survives_errors(capsys):
    from retriva.change_sets.__main__ import main

    class Flaky:
        calls = 0

        def expire_due(self, now):
            Flaky.calls += 1
            if Flaky.calls == 2:
                raise RuntimeError("database restarting")
            return 3

    slept = []
    assert main(["expire", "--every", "3600"], store=Flaky(),
                sleep=slept.append, max_runs=3) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == ['{"expired": 3}',
                     '{"expired": null, "error": "RuntimeError"}',
                     '{"expired": 3}']
    assert slept == [3600, 3600]


def test_expire_interval_has_a_floor():
    from retriva.change_sets.__main__ import main
    with pytest.raises(SystemExit):
        main(["expire", "--every", "5"], store=object())


def test_cli_registers_the_stream():
    from retriva.infrastructure.postgres.migrate import (
        CORE_STREAM_PROVIDER_MODULES, _registry_from)
    assert "retriva.change_sets.migrations" in CORE_STREAM_PROVIDER_MODULES
    registry = _registry_from("")
    assert "core.change_sets" in registry.stream_ids()
    ordered = [p.stream_id for p in registry.providers_in_order()]
    assert ordered.index("core.platform") < ordered.index("core.change_sets")
