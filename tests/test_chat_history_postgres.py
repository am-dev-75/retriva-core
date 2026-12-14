# SPDX-License-Identifier: Apache-2.0
"""Spec 042 Phase 1: the ``core.chat`` store on a real scratch cluster.

Migration and verifier, forced RLS fail-closed, tenant and principal
isolation, the §8 write transaction (sequence, idempotency, pending
completion, finalize, fail, lease recovery), the history DTO, reset,
soft delete, no runtime DELETE, and the down-migration refusal.
Synthetic conversations only."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

psycopg2 = pytest.importorskip("psycopg2")

from retriva.chat_history import domain as d  # noqa: E402
from retriva.chat_history.postgres import PostgresChatStore  # noqa: E402
from retriva.chat_history.verify import verify_chat_store  # noqa: E402
from retriva.infrastructure.postgres.migrations import (  # noqa: E402
    MigrationError,
    downgrade as framework_downgrade,
    load_provider_registry,
    upgrade as framework_upgrade,
)

DB = "retriva_pg_test_chat_history"
T, T2 = "tenant-a", "tenant-b"
ALICE, BOB = "alice", "bob"


@pytest.fixture(scope="module")
def chat_db(pg_platform_stack):
    settings = pg_platform_stack.fresh_database(DB)
    registry = load_provider_registry("")
    from retriva.chat_history.migrations import chat_provider
    registry.register_core_stream(chat_provider())
    result = framework_upgrade(registry, settings)
    applied = result["core.chat"][0]["applied"]
    assert [a["version"] for a in applied] == [1]
    return SimpleNamespace(settings=settings, registry=registry,
                           stack=pg_platform_stack)


@pytest.fixture
def clock():
    return [datetime.now(timezone.utc)]


@pytest.fixture
def store(chat_db, clock):
    return PostgresChatStore(chat_db.settings, clock=lambda: clock[0])


def _turn(store, conv, text, key=None, tenant=T, owner=ALICE,
          answer="ok"):
    user, _ = store.append_user_message(tenant, owner, conv, text,
                                        idempotency_key=key)
    pending, outcome = store.create_pending_assistant(
        tenant, owner, conv, user["message_id"])
    assert outcome == "created"
    if answer is not None:
        store.finalize_assistant(tenant, owner, conv,
                                 pending["message_id"], answer)
    return user, pending


def _runtime(chat_db, tenant=None):
    conn = psycopg2.connect(**chat_db.settings.connection_kwargs("core"))
    cur = conn.cursor()
    if tenant is not None:
        cur.execute("SELECT set_config('app.current_tenant', %s, false)",
                    (tenant,))
    return conn, cur


def test_upgrade_is_idempotent_and_registered(chat_db):
    from retriva.infrastructure.postgres.migrate import (
        CORE_STREAM_PROVIDER_MODULES)
    assert "retriva.chat_history.migrations" in CORE_STREAM_PROVIDER_MODULES
    again = framework_upgrade(chat_db.registry, chat_db.settings)
    assert again["core.chat"][0]["applied"] == []


def test_verifier_is_green(chat_db):
    result = verify_chat_store(chat_db.settings)
    assert result["ok"], [c for c in result["checks"] if not c["ok"]]
    assert {c["check"] for c in result["checks"]} >= {
        "chat_rls_forced", "chat_tenant_policies",
        "chat_runtime_grants_exact", "chat_public_has_nothing"}


def test_rls_fails_closed_without_tenant(chat_db, store):
    store.create_conversation(T, ALICE)
    conn, cur = _runtime(chat_db)
    try:
        cur.execute("SELECT count(*) FROM chat.conversations")
        assert cur.fetchone()[0] == 0
        with pytest.raises(psycopg2.Error):
            cur.execute(
                "INSERT INTO chat.conversations (tenant_id, conversation_id, "
                "owner_principal_id, history_policy_version, expires_at) "
                "VALUES ('tenant-a', 'conv_' || md5('x'), 'alice', 'v', "
                "now() + interval '1 day')")
    finally:
        conn.rollback()
        conn.close()


def test_runtime_role_cannot_delete_or_truncate(chat_db, store):
    store.create_conversation(T, ALICE)
    for statement in ("DELETE FROM chat.messages",
                      "DELETE FROM chat.conversations",
                      "TRUNCATE chat.retention_events",
                      "UPDATE chat.retention_events SET reason_code = 'X'"):
        conn, cur = _runtime(chat_db, T)
        try:
            with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                cur.execute(statement)
        finally:
            conn.rollback()
            conn.close()


def test_tenant_and_principal_isolation_is_opaque(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    _turn(store, conv, "Quali campagne ha Esempio Srl?")
    with pytest.raises(d.ConversationNotFound):
        store.get_conversation(T, BOB, conv)
    with pytest.raises(d.ConversationNotFound):
        store.get_conversation(T2, ALICE, conv)
    with pytest.raises(d.ConversationNotFound):
        store.list_messages(T2, ALICE, conv)
    with pytest.raises(d.ConversationNotFound):
        store.append_user_message(T, BOB, conv, "ciao")
    assert all(c["conversation_id"] != conv
               for c in store.list_conversations(T, BOB))


def test_write_transaction_sequence_title_and_dto(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    u1, a1 = _turn(store, conv, "Mostrami le aziende di Pisa",
                   answer="Ecco 3 aziende.")
    u2, a2 = _turn(store, conv, "E quelle di Lucca?", answer="Ecco 2.")
    assert [u1["sequence_number"], a1["sequence_number"],
            u2["sequence_number"], a2["sequence_number"]] == [1, 2, 3, 4]
    meta = store.get_conversation(T, ALICE, conv)
    assert meta["title"] == "Mostrami le aziende di Pisa"
    assert meta["title_source"] == "derived"
    assert meta["message_count"] == 4
    u3, _ = store.append_user_message(T, ALICE, conv, "E Livorno?")
    ctx = store.history_context(T, ALICE, conv,
                                before_sequence=u3["sequence_number"])
    assert [t.role for t in ctx.turns] == ["user", "assistant"] * 2
    assert [t.content for t in ctx.turns][-1] == "Ecco 2."
    assert "E Livorno?" not in [t.content for t in ctx.turns]
    assert ctx.lineage_id.startswith("lin_")
    assert ctx.policy_version == d.HISTORY_POLICY_VERSION


def test_idempotent_replay_and_conflict(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    first, replayed = store.append_user_message(
        T, ALICE, conv, "ciao", idempotency_key="key-00000001")
    again, replayed2 = store.append_user_message(
        T, ALICE, conv, "ciao", idempotency_key="key-00000001")
    assert (replayed, replayed2) == (False, True)
    assert again["message_id"] == first["message_id"]
    with pytest.raises(d.IdempotencyConflict):
        store.append_user_message(T, ALICE, conv, "altro",
                                  idempotency_key="key-00000001")
    assert store.get_conversation(T, ALICE, conv)["message_count"] == 1


def test_completion_is_unique_replayed_or_resumed(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    user, pending = _turn(store, conv, "ciao", answer=None)
    resumed, outcome = store.create_pending_assistant(
        T, ALICE, conv, user["message_id"])
    assert outcome == "resumed"
    assert resumed["message_id"] == pending["message_id"]
    store.finalize_assistant(T, ALICE, conv, pending["message_id"], "salve")
    done, outcome = store.create_pending_assistant(
        T, ALICE, conv, user["message_id"])
    assert outcome == "complete" and done["content"] == "salve"
    with pytest.raises(d.StateConflict):
        store.finalize_assistant(T, ALICE, conv, pending["message_id"],
                                 "di nuovo")


def test_failed_pending_and_expired_turns_stay_out_of_history(store, clock):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    _turn(store, conv, "uno", answer="risposta uno")
    u2, a2 = _turn(store, conv, "due", answer=None)
    assert store.fail_assistant(T, ALICE, conv, a2["message_id"],
                                "CHAT_PROVIDER_FAILED")
    _, a3 = _turn(store, conv, "tre", answer=None)
    clock[0] += timedelta(seconds=d.COMPLETION_LEASE_SECONDS + 1)
    u4, _ = store.append_user_message(T, ALICE, conv, "quattro")
    visible = store.list_messages(T, ALICE, conv)
    status = {m["message_id"]: m["status"] for m in visible}
    assert status[a2["message_id"]] == "failed"
    assert status[a3["message_id"]] == "failed"  # lease expired
    ctx = store.history_context(T, ALICE, conv,
                                before_sequence=u4["sequence_number"])
    assert [t.content for t in ctx.turns] == ["uno", "risposta uno"]


# -- Spec 059: the interruption record -------------------------------------

_CTX = {"planes": ["DATA"], "families": [], "admission": "PROPOSE"}


def test_a_cancelled_turn_keeps_its_context_and_is_the_interruption(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    _turn(store, conv, "uno", answer="risposta uno")
    u2, a2 = _turn(store, conv, "procedi con l'opzione 2", answer=None)
    ctx = dict(_CTX, interrupted={"reason": "CANCELLED",
                                  "request_message_id": u2["message_id"]})
    assert store.fail_assistant(T, ALICE, conv, a2["message_id"],
                                "CHAT_CANCELLED", cancelled=True,
                                turn_context=ctx)
    u3, _ = store.append_user_message(T, ALICE, conv, "continua")
    hist = store.history_context(T, ALICE, conv,
                                 before_sequence=u3["sequence_number"])
    # The cancelled exchange stays out of the replayed turns ...
    assert [t.content for t in hist.turns] == ["uno", "risposta uno"]
    # ... and is reported as the interruption, with its request.
    it = hist.interrupted
    assert it["status"] == "cancelled"
    assert it["error_code"] == "CHAT_CANCELLED"
    assert it["turn_context"]["planes"] == ["DATA"]
    assert it["request"]["content"] == "procedi con l'opzione 2"
    assert hist.as_dict()["interrupted"]["assistant_message_id"] == \
        a2["message_id"]


def test_a_failed_turn_without_context_is_still_an_interruption(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    u1, a1 = _turn(store, conv, "uno", answer=None)
    store.fail_assistant(T, ALICE, conv, a1["message_id"],
                         "CHAT_PROVIDER_FAILED")
    u2, _ = store.append_user_message(T, ALICE, conv, "riprova")
    it = store.history_context(T, ALICE, conv,
                               before_sequence=u2["sequence_number"]
                               ).interrupted
    assert it["status"] == "failed" and it["turn_context"] == {}
    assert it["request"]["message_id"] == u1["message_id"]


def test_a_limit_answer_is_an_interruption_and_a_chain_names_the_request(
        store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    u1, a1 = _turn(store, conv, "arricchisci i domini", answer=None)
    rec = {"reason": "ITERATION_LIMIT", "request_message_id": u1["message_id"]}
    store.finalize_assistant(T, ALICE, conv, a1["message_id"],
                             "limite raggiunto",
                             turn_context=dict(_CTX, interrupted=rec))
    # A resume that is itself cancelled keeps naming the first request.
    u2, a2 = _turn(store, conv, "continua", answer=None)
    store.fail_assistant(T, ALICE, conv, a2["message_id"], "CHAT_CANCELLED",
                         cancelled=True,
                         turn_context=dict(_CTX, interrupted=dict(
                             rec, reason="CANCELLED")))
    u3, _ = store.append_user_message(T, ALICE, conv, "continua")
    it = store.history_context(T, ALICE, conv,
                               before_sequence=u3["sequence_number"]
                               ).interrupted
    assert it["turn_context"]["interrupted"]["reason"] == "CANCELLED"
    assert it["request"]["content"] == "arricchisci i domini"
    assert it["latest_user_message_id"] == u2["message_id"]


def test_a_complete_answer_is_no_interruption(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    _turn(store, conv, "uno", answer="risposta uno")
    u2, _ = store.append_user_message(T, ALICE, conv, "riprova")
    assert store.history_context(
        T, ALICE, conv, before_sequence=u2["sequence_number"]
    ).interrupted is None


def test_window_keeps_recent_exchanges_and_records_drops(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    for i in range(8):
        _turn(store, conv, f"domanda {i}", answer=f"risposta {i}")
    ctx = store.history_context(T, ALICE, conv, max_messages=12)
    assert len(ctx.turns) == 12
    assert ctx.turns[0].content == "domanda 2"
    assert ctx.dropped_sequence_ranges == ((1, 4),)


def test_reset_context_keeps_transcript(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    _turn(store, conv, "prima", answer="a")
    store.reset_context(T, ALICE, conv)
    _turn(store, conv, "dopo", answer="b")
    ctx = store.history_context(T, ALICE, conv)
    assert [t.content for t in ctx.turns] == ["dopo", "b"]
    assert len(store.list_messages(T, ALICE, conv)) == 4


def test_tool_summaries_are_minimized_and_refs_closed(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    user, pending = _turn(store, conv, "analizza il file", answer=None)
    store.finalize_assistant(
        T, ALICE, conv, pending["message_id"], "Analisi pronta.",
        structured_payload={"tool_summaries": [{
            "tool_name": "analyze_import", "status": "ok", "count": 3,
            "rows": [{"secret": "x"}],
            "refs": [{"type": "import_batch", "id": "imp_0001"}]}]},
        refs=[d.ResourceRef("import_batch", "imp_0001",
                            tool_name="analyze_import")])
    ctx = store.history_context(T, ALICE, conv)
    summary = ctx.turns[-1].tool_summaries[0]
    assert "rows" not in summary
    assert ctx.refs == ({"type": "import_batch", "id": "imp_0001"},)
    with pytest.raises(d.ValidationFailed):
        d.ResourceRef("password", "x").validated()
    with pytest.raises(d.ValidationFailed):
        d.minimized_tool_summary({"refs": [{"type": "secret", "id": "1"}]})


def test_limits_are_typed(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    with pytest.raises(d.MessageTooLarge):
        store.append_user_message(T, ALICE, conv, "x" * (32 * 1024 + 1))
    with pytest.raises(d.ValidationFailed):
        store.update_conversation(T, ALICE, conv, title="t" * 201)
    with pytest.raises(d.RetentionPolicyViolation):
        store.create_conversation(T, ALICE, retention_days=400)


def test_archive_rename_delete_and_listing(store, clock):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    _turn(store, conv, "archiviami", answer="ok")
    before = store.get_conversation(T, ALICE, conv)
    out = store.update_conversation(T, ALICE, conv,
                                    expected_row_version=before["row_version"],
                                    title="Duplicati", lifecycle_state="archived")
    assert out["title_source"] == "manual"
    assert out["expires_at"] == before["expires_at"]  # D-4
    with pytest.raises(d.StateConflict):
        store.update_conversation(T, ALICE, conv,
                                  expected_row_version=before["row_version"],
                                  title="x")
    listed = store.list_conversations(T, ALICE, states=("archived",))
    assert conv in [c["conversation_id"] for c in listed]
    deleted = store.soft_delete(T, ALICE, conv)
    assert deleted["purge_after"] > clock[0] + timedelta(days=29)
    assert store.soft_delete(T, ALICE, conv)["already"] is True
    with pytest.raises(d.ConversationInvalid):
        store.list_messages(T, ALICE, conv)
    with pytest.raises(d.ConversationInvalid):
        store.history_context(T, ALICE, conv)
    for states in (("active",), ("archived",), ("expired",)):
        assert conv not in [c["conversation_id"] for c in
                            store.list_conversations(T, ALICE,
                                                     states=states)]


def test_retention_expiry_and_activity_clock(store, clock):
    conv = store.create_conversation(T, ALICE, retention_days=1)[
        "conversation_id"]
    clock[0] += timedelta(hours=20)
    _turn(store, conv, "ancora qui", answer="sì")
    clock[0] += timedelta(hours=20)
    assert store.get_conversation(T, ALICE, conv)[
        "lifecycle_state"] == "active"
    clock[0] += timedelta(days=2)
    assert store.get_conversation(T, ALICE, conv)[
        "lifecycle_state"] == "expired"
    with pytest.raises(d.ConversationInvalid):
        store.append_user_message(T, ALICE, conv, "ci sei?")


def test_concurrent_appends_get_distinct_sequences(store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    seqs, errors = [], []

    def send(i):
        try:
            msg, _ = store.append_user_message(T, ALICE, conv, f"m{i}")
            seqs.append(msg["sequence_number"])
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=send, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert sorted(seqs) == list(range(1, 9))


def test_retention_events_are_content_free(chat_db, store):
    conv = store.create_conversation(T, ALICE)["conversation_id"]
    _turn(store, conv, "testo riservato Alfa", answer="risposta Beta")
    store.reset_context(T, ALICE, conv)
    conn, cur = _runtime(chat_db, T)
    try:
        cur.execute("SELECT action, metadata::text FROM chat.retention_events "
                    "WHERE conversation_id = %s", (conv,))
        rows = cur.fetchall()
    finally:
        conn.close()
    assert {r[0] for r in rows} == {"create", "reset_context"}
    assert all("Alfa" not in r[1] and "Beta" not in r[1] for r in rows)


def test_down_migration_refuses_while_conversations_exist(chat_db, store):
    store.create_conversation(T, ALICE)
    with pytest.raises((MigrationError, psycopg2.Error)) as info:
        framework_downgrade(chat_db.registry, chat_db.settings,
                            stream="core.chat", to=0,
                            confirm_destructive=True)
    assert "CHAT_DOWNGRADE_REFUSED" in str(info.value)
    conn, cur = _runtime(chat_db, T)
    try:
        cur.execute("SELECT count(*) FROM chat.conversations")
        assert cur.fetchone()[0] > 0
    finally:
        conn.close()
