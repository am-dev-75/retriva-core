# SPDX-License-Identifier: Apache-2.0
"""Spec 052 Phase 1 (§5, §6; acceptance A, B): the operation contract and
the change-set service, with the in-memory store and a demo module."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from retriva.change_sets.domain import SetStatus, preview_hash
from retriva.change_sets.operations import (
    ApplyResult,
    DeclarationError,
    ItemResult,
    Operation,
    OperationDeclaration,
    OperationRegistry,
    PreparationInvalid,
    PreparedChange,
    TargetAmbiguous,
)
from retriva.change_sets.service import (
    ChangeSetExpired,
    ChangeSetNotOpen,
    ChangeSetService,
    PreviewHashMismatch,
    TargetConfirmationRequired,
    UnknownItems,
    default_role_checker,
)
from retriva.change_sets.store import InMemoryChangeSetStore

T = "tenant-a"
S = "sess-1"


def decl(operation_id="demo.set_value", **over):
    base = dict(
        operation_id=operation_id, effect="STATE_CHANGE", destructive=False,
        permission=f"{operation_id.split('.')[0]}:EDIT",
        target_identity="STRONG_IDENTIFIER", reversibility="REVERSIBLE",
        params_schema={"type": "object", "additionalProperties": False,
                       "required": ["key", "value"],
                       "properties": {"key": {"type": "string"},
                                      "value": {"type": "string"}}},
        title="Set a value", description="Set one value of the demo store.")
    base.update(over)
    return OperationDeclaration(**base)


class DemoModule:
    """A business store with versions; prepare reads, apply writes."""

    def __init__(self):
        self.data = {"acme": ("old.example", 1), "beta": ("b.example", 1)}
        self.writes = 0
        self.applied_items = {}

    def prepare(self, args, ctx):
        key = args["key"]
        if key == "ambiguous":
            raise TargetAmbiguous("name only", [{"id": "x"}, {"id": "y"}])
        if key not in self.data:
            raise PreparationInvalid("unknown target")
        before, version = self.data[key]
        return PreparedChange(
            title=f"Set {key}",
            preview={"target": key, "before": before, "after": args["value"]},
            preconditions={"version": str(version)}, target_label=key)

    def apply(self, item, ctx):
        if item.item_id in self.applied_items:              # idempotent
            return self.applied_items[item.item_id]
        if not ctx.has_permission(item.permission):
            return ApplyResult(ItemResult.DENIED, "no permission")
        key = item.args["key"]
        _, version = self.data[key]
        if str(version) != item.preconditions["version"]:
            return ApplyResult(ItemResult.STALE, "changed since preview")
        if item.args["value"] == "boom":
            raise RuntimeError("module failure")
        self.data[key] = (item.args["value"], version + 1)
        self.writes += 1
        result = ApplyResult(ItemResult.APPLIED, result={"key": key})
        self.applied_items[item.item_id] = result
        return result


@pytest.fixture
def env():
    now = [datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)]
    module = DemoModule()
    registry = OperationRegistry()
    registry.register(Operation(decl(), module.prepare, module.apply))
    registry.register(Operation(
        decl("demo.delete_value", destructive=True,
             reversibility="IRREVERSIBLE", title="Delete a value"),
        module.prepare, module.apply))
    grants = {"alice": {"*"}, "bob": set()}
    service = ChangeSetService(
        InMemoryChangeSetStore(), registry,
        lambda principal, perm: default_role_checker(
            grants.get(principal, set()))(principal, perm),
        clock=lambda: now[0])

    class Env:
        pass
    e = Env()
    e.now, e.module, e.service, e.registry = now, module, service, registry
    return e


def propose(env, key="acme", value="new.example", principal="alice",
            op="demo.set_value"):
    return env.service.propose(tenant_id=T, session_id=S,
                               principal_id=principal, operation_id=op,
                               args={"key": key, "value": value})


def commit(env, cs, principal="alice", **kw):
    return env.service.commit(
        tenant_id=T, change_set_id=cs.change_set_id, committer_id=principal,
        preview_hash_seen=env.service.preview_hash_of(cs), **kw)


# --- A. contract and registry -------------------------------------------------

@pytest.mark.parametrize("over", [
    {"operation_id": "Bad"}, {"operation_id": "nodot"},
    {"permission": "demo:edit"}, {"permission": "other:EDIT"},
    {"effect": "READ"}, {"destructive": True, "effect": "STAGING"},
    {"title": ""}, {"description": ""},
    {"params_schema": {"type": "object", "properties": {}}},
    {"params_schema": {"type": "object", "additionalProperties": False,
                       "properties": {"k": {}}}},
    {"params_schema": {"type": "object", "additionalProperties": False,
                       "properties": {}, "required": ["k"]}},
])
def test_declaration_rejects_contract_breaks(over):
    with pytest.raises(DeclarationError):
        decl(**over)


def test_registry_rejects_duplicates_and_unknown():
    registry = OperationRegistry()
    m = DemoModule()
    registry.register(Operation(decl(), m.prepare, m.apply))
    with pytest.raises(DeclarationError):
        registry.register(Operation(decl(), m.prepare, m.apply))
    with pytest.raises(KeyError):
        registry.get("demo.nothing")


def test_prepare_writes_nothing_and_validates_args(env):
    out = propose(env)
    assert env.module.writes == 0
    assert out.item.preview == {"target": "acme", "before": "old.example",
                                "after": "new.example"}
    assert out.item.can_commit_proposer is True
    with pytest.raises(PreparationInvalid):
        env.service.propose(tenant_id=T, session_id=S, principal_id="alice",
                            operation_id="demo.set_value",
                            args={"key": "acme", "value": 3})
    with pytest.raises(PreparationInvalid):
        env.service.propose(tenant_id=T, session_id=S, principal_id="alice",
                            operation_id="demo.set_value",
                            args={"key": "acme", "value": "x", "extra": 1})


def test_ambiguous_target_adds_no_item(env):
    with pytest.raises(TargetAmbiguous) as err:
        propose(env, key="ambiguous")
    assert len(err.value.candidates) == 2
    assert env.service.current(T, S) is None


def test_proposer_without_permission_is_told(env):
    out = propose(env, principal="bob")
    assert out.item.can_commit_proposer is False


# --- B. change sets and commit ---------------------------------------------------

def test_items_append_in_order_and_can_be_removed(env):
    a = propose(env, key="acme").item
    b = propose(env, key="beta").item
    cs = env.service.current(T, S)
    assert [i.item_id for i in cs.items] == [a.item_id, b.item_id]
    cs = env.service.remove_item(T, cs.change_set_id, a.item_id)
    assert [i.item_id for i in cs.items] == [b.item_id]


def test_commit_all_applies_and_closes(env):
    propose(env, key="acme")
    propose(env, key="beta", value="b2.example")
    cs = commit(env, env.service.current(T, S))
    assert cs.status is SetStatus.COMMITTED
    assert {i.result for i in cs.items} == {ItemResult.APPLIED}
    assert env.module.data["acme"][0] == "new.example"
    assert cs.committed_by == "alice"


def test_preview_hash_mismatch_applies_nothing(env):
    propose(env)
    cs = env.service.current(T, S)
    with pytest.raises(PreviewHashMismatch):
        env.service.commit(tenant_id=T, change_set_id=cs.change_set_id,
                           committer_id="alice", preview_hash_seen="0" * 64)
    seen = env.service.preview_hash_of(cs)
    propose(env, key="beta")                       # the set changed
    with pytest.raises(PreviewHashMismatch):
        env.service.commit(tenant_id=T, change_set_id=cs.change_set_id,
                           committer_id="alice", preview_hash_seen=seen)
    assert env.module.writes == 0


def test_committer_without_permission_is_denied(env):
    propose(env)
    cs = commit(env, env.service.current(T, S), principal="bob")
    assert cs.items[0].result is ItemResult.DENIED
    assert cs.status is SetStatus.FAILED and env.module.writes == 0


def test_changed_precondition_is_stale(env):
    propose(env)
    env.module.data["acme"] = ("other.example", 2)  # someone changed it
    cs = commit(env, env.service.current(T, S))
    assert cs.items[0].result is ItemResult.STALE
    assert env.module.data["acme"] == ("other.example", 2)


def test_module_failure_stops_and_reports_partial(env):
    propose(env, key="acme")
    propose(env, key="beta", value="boom")
    propose(env, key="acme", value="third.example")
    cs = commit(env, env.service.current(T, S))
    results = [i.result for i in cs.items]
    assert results == [ItemResult.APPLIED, ItemResult.FAILED,
                       ItemResult.PENDING]
    assert cs.status is SetStatus.OPEN              # the third is still pending


def test_partial_commit_reports_partially_committed(env):
    propose(env, key="acme")
    propose(env, key="beta")
    env.module.data["beta"] = ("x", 9)               # beta goes stale
    cs = commit(env, env.service.current(T, S))
    assert cs.status is SetStatus.PARTIALLY_COMMITTED


def test_commit_selected_leaves_the_rest_open(env):
    a = propose(env, key="acme").item
    b = propose(env, key="beta").item
    cs = commit(env, env.service.current(T, S), item_ids=[b.item_id])
    assert cs.status is SetStatus.OPEN
    assert cs.item(a.item_id).result is ItemResult.PENDING
    assert cs.item(b.item_id).result is ItemResult.APPLIED
    with pytest.raises(UnknownItems):
        commit(env, cs, item_ids=["ci_nope"])


def test_commit_is_idempotent(env):
    propose(env)
    cs = env.service.current(T, S)
    seen = env.service.preview_hash_of(cs)
    first = env.service.commit(tenant_id=T, change_set_id=cs.change_set_id,
                               committer_id="alice", preview_hash_seen=seen)
    again = env.service.commit(tenant_id=T, change_set_id=cs.change_set_id,
                               committer_id="alice", preview_hash_seen=seen)
    assert first.status is again.status is SetStatus.COMMITTED
    assert env.module.writes == 1


def test_selected_commit_replay_is_idempotent(env):
    propose(env, key="acme")
    b = propose(env, key="beta").item
    cs = env.service.current(T, S)
    seen = env.service.preview_hash_of(cs)
    for _ in range(2):
        env.service.commit(tenant_id=T, change_set_id=cs.change_set_id,
                           committer_id="alice", preview_hash_seen=seen,
                           item_ids=[b.item_id])
    assert env.module.writes == 1


def test_expired_set_cannot_be_committed(env):
    propose(env)
    cs = env.service.current(T, S)
    seen = env.service.preview_hash_of(cs)
    env.now[0] += timedelta(hours=24)
    with pytest.raises(ChangeSetExpired):
        env.service.commit(tenant_id=T, change_set_id=cs.change_set_id,
                           committer_id="alice", preview_hash_seen=seen)
    assert env.service.current(T, S) is None
    assert env.module.writes == 0
    # The next proposal opens a new set.
    assert propose(env).change_set.change_set_id != cs.change_set_id


def test_expire_due_closes_open_sets(env):
    propose(env)
    env.now[0] += timedelta(hours=25)
    assert env.service.expire_due() == 1


def test_destructive_items_need_the_target_confirmation(env):
    propose(env, op="demo.delete_value", value="")
    cs = env.service.current(T, S)
    with pytest.raises(TargetConfirmationRequired):
        commit(env, cs)
    assert env.module.writes == 0
    cs = commit(env, cs, target_confirmations=["acme"])
    assert cs.status is SetStatus.COMMITTED


def test_discarded_set_is_closed(env):
    propose(env)
    cs = env.service.discard(T, env.service.current(T, S).change_set_id)
    assert cs.status is SetStatus.DISCARDED
    with pytest.raises(ChangeSetNotOpen):
        commit(env, cs)
    assert env.module.writes == 0


def test_sets_are_invisible_across_tenants(env):
    cs = propose(env).change_set
    from retriva.change_sets.service import ChangeSetNotFound
    with pytest.raises(ChangeSetNotFound):
        env.service.get("tenant-b", cs.change_set_id)
    assert env.service.current("tenant-b", S) is None


def test_preview_hash_covers_what_is_shown(env):
    propose(env)
    cs = env.service.current(T, S)
    h = preview_hash(cs.items)
    cs.items[0].preview["after"] = "tampered"
    assert preview_hash(cs.items) != h


def test_default_role_checker():
    every = default_role_checker()
    assert every("alice", "crm:APPROVE")
    module = default_role_checker(["crm:*"])
    assert module("a", "crm:APPROVE") and not module("a", "kb:EDIT")
    exact = default_role_checker(["crm:APPROVE"])
    assert exact("a", "crm:APPROVE") and not exact("a", "crm:REVOKE")
    assert not every("", "crm:APPROVE")


def test_counters_are_content_free(env):
    propose(env)
    commit(env, env.service.current(T, S))
    keys = " ".join(env.service.counters())
    assert "new.example" not in keys and "acme" not in keys
    assert "proposal:demo.set_value:PREPARED" in env.service.counters()


# --- a prepared change over a column limit -------------------------------------

def _rows_module(rows):
    def prepare(args, ctx):
        return PreparedChange(
            title="Insert rows",
            preview={"kind": "data_rows",
                     "rows": [{"label": f"Row {i}", "columns": [
                         {"column": "note", "before": None,
                          "after": "x" * 600}]} for i in range(rows)]},
            preconditions={}, target_label=None)
    return prepare


def test_a_preview_over_the_limit_is_invalid_and_stores_nothing(env):
    env.registry.register(Operation(decl("demo.insert_rows"),
                                    _rows_module(200), lambda i, c: None))
    with pytest.raises(PreparationInvalid) as err:
        env.service.propose(tenant_id=T, session_id=S, principal_id="alice",
                            operation_id="demo.insert_rows",
                            args={"key": "k", "value": "v"})
    message = str(err.value)
    assert "Propose at most" in message and "nothing was prepared" in message
    fit = int(message.split("Propose at most ")[1].split()[0])
    assert 1 <= fit < 200
    # No empty set is left behind.
    assert env.service.current(T, S) is None


def test_a_split_that_fits_is_prepared(env):
    env.registry.register(Operation(decl("demo.insert_rows"),
                                    _rows_module(90), lambda i, c: None))
    out = env.service.propose(tenant_id=T, session_id=S, principal_id="alice",
                              operation_id="demo.insert_rows",
                              args={"key": "k", "value": "v"})
    assert len(out.change_set.items) == 1
