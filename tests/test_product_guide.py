"""Spec 051 Phase 2 (§5, §6, §9, §11): product-guide editions and the
operator command.  Provisioning runs against fake ports; the registry and
staging adapters run against an isolated registry and a temp storage dir.
No vector store, worker or network is used.
"""

from __future__ import annotations

import io
import json
import os
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import pytest

from retriva.domain.kb import SYSTEM_KB_ID, SYSTEM_KB_NAME, KBRegistry
from retriva.product_guide import provision
from retriva.product_guide.__main__ import main
from retriva.product_guide.edition import (EditionError, build_edition,
                                           parse_features)

FEATURES = {"AGENT_PLANE_HINT_ENABLED": True,
            "AGENT_CRM_PRESENCE_TOOLS_ENABLED": False}


def page(page_id, lang, title, body, applies_to=(), since="1.10.0",
         extra=""):
    flags = "[" + ", ".join(applies_to) + "]"
    return (f"---\npage_id: {page_id}\nlanguage: {lang}\n"
            f"title: \"{title}\"\napplies_to: {flags}\nsince: \"{since}\"\n"
            f"{extra}---\n{body}\n")


def tree(pages):
    root = Path(tempfile.mkdtemp(prefix="guide-"))
    for (lang, name), text in pages.items():
        (root / lang).mkdir(parents=True, exist_ok=True)
        (root / lang / name).write_text(text, encoding="utf-8")
    return root


def good_tree():
    return tree({
        ("it", "chat-plane.md"): page(
            "chat-plane", "it", "Da dove arriva la risposta",
            "Scegli Auto, Documenti o Database aziendale.\n\n## Fonti\n"
            "- spec 050 §10", applies_to=["AGENT_PLANE_HINT_ENABLED"]),
        ("en", "chat-plane.md"): page(
            "chat-plane", "en", "Where the answer comes from",
            "Choose Auto, Documents or Company database.\n\n## Sources\n"
            "- spec 050 §10", applies_to=["AGENT_PLANE_HINT_ENABLED"]),
        ("it", "presence.md"): page(
            "presence", "it", "Verifica dei contatti",
            "Controlla se un'azienda è già stata contattata.",
            applies_to=["AGENT_CRM_PRESENCE_TOOLS_ENABLED"]),
        ("en", "presence.md"): page(
            "presence", "en", "Contact check",
            "Check whether a company was already contacted.",
            applies_to=["AGENT_CRM_PRESENCE_TOOLS_ENABLED"]),
    })


# ---------------------------------------------------------------------------
# Editions (acceptance B)
# ---------------------------------------------------------------------------

def test_edition_is_deterministic_and_strips_sources():
    root = good_tree()
    a = build_edition(root, FEATURES, "1.10.0")
    b = build_edition(root, dict(FEATURES), "1.10.0")
    assert a.digest == b.digest and len(a.pages) == 4
    chat = next(p for p in a.pages if p.ref == "it/chat-plane")
    assert "Fonti" not in chat.text and "spec 050" not in chat.text
    assert chat.text.startswith("# Da dove arriva la risposta")


def test_disabled_feature_gets_a_stub_in_its_language():
    edition = build_edition(good_tree(), FEATURES, "1.10.0")
    it = next(p for p in edition.pages if p.ref == "it/presence")
    en = next(p for p in edition.pages if p.ref == "en/presence")
    assert it.stub and "non è attiva in questa installazione" in it.text
    assert en.stub and "not enabled in this installation" in en.text
    assert "contattata" not in it.text
    enabled = build_edition(good_tree(), {**FEATURES,
                                          "AGENT_CRM_PRESENCE_TOOLS_ENABLED": True},
                            "1.10.0")
    assert not next(p for p in enabled.pages if p.ref == "it/presence").stub
    assert enabled.digest != edition.digest


@pytest.mark.parametrize("pages, expected", [
    ({("it", "a.md"): page("a", "it", "A", "x"),
      ("en", "a.md"): page("a", "en", "A", "x", extra="owner: me\n")},
     "unknown keys"),
    ({("it", "a.md"): page("a", "it", "A", "x")}, "missing its en twin"),
    ({("it", "a.md"): page("a", "it", "A", "x", applies_to=["NOT_DECLARED"]),
      ("en", "a.md"): page("a", "en", "A", "x", applies_to=["NOT_DECLARED"])},
     "not declared"),
    ({("it", "a.md"): page("a", "it", "A", "scrivi a mario@example.com"),
      ("en", "a.md"): page("a", "en", "A", "x")}, "email address"),
    ({("it", "a.md"): page("a", "it", "A", "server 10.0.0.12"),
      ("en", "a.md"): page("a", "en", "A", "x")}, "IP address"),
    ({("it", "a.md"): page("a", "it", "A", "il cliente cust_0007"),
      ("en", "a.md"): page("a", "en", "A", "x")}, "customer identifier"),
    ({("it", "a.md"): page("a", "it", "A", "api_key: abc"),
      ("en", "a.md"): page("a", "en", "A", "x")}, "credential"),
    ({("it", "a.md"): "no front matter\n",
      ("en", "a.md"): page("a", "en", "A", "x")}, "missing front matter"),
    ({("it", "a.md"): page("b", "it", "A", "x"),
      ("en", "a.md"): page("a", "en", "A", "x")}, "path must be"),
    ({("it", "a.md"): page("a", "it", "A", "x", since="soon"),
      ("en", "a.md"): page("a", "en", "A", "x")}, "since must be"),
])
def test_invalid_trees_are_rejected(pages, expected):
    with pytest.raises(EditionError) as err:
        build_edition(tree(pages), FEATURES, "1.10.0")
    assert any(expected in e for e in err.value.errors), err.value.errors


def test_version_must_be_a_release_tag():
    with pytest.raises(EditionError):
        build_edition(good_tree(), FEATURES, "main")


def test_parse_features_keeps_flags_only_as_booleans():
    flags = parse_features(
        "# comment\nexport AGENT_PLANE_HINT_ENABLED=true\n"
        "AGENT_KB_TOOL_ENABLED='0'\nlowercase=1\nOPENAI_API_KEY=sk-secret\n")
    assert flags["AGENT_PLANE_HINT_ENABLED"] is True
    assert flags["AGENT_KB_TOOL_ENABLED"] is False
    assert "lowercase" not in flags
    assert flags["OPENAI_API_KEY"] is False          # a boolean, never the value
    assert "sk-secret" not in json.dumps(flags)


# ---------------------------------------------------------------------------
# Provisioning with fake ports (acceptance C)
# ---------------------------------------------------------------------------

class FakeStore:
    def __init__(self, collections=("t1",)):
        self.collections = list(collections)
        self.kbs = {}                 # collection -> settings dict
        self.other_names = {}         # collection -> set of KB names
        self.pages = {}               # collection -> set of refs
        self.submitted = []
        self.evidence = []
        self.fail_refs = set()
        self._jobs = {}

    def ports(self):
        return provision.Ports(
            list_collections=lambda: list(self.collections),
            kb_state=self.kb_state, name_taken=self.name_taken,
            create_kb=self.create_kb, set_markers=self.set_markers,
            delete_kb=self.delete_kb, stage_page=self.stage_page,
            submit_page=self.submit_page, wait_jobs=self.wait_jobs,
            present_pages=lambda c: set(self.pages.get(c, set())),
            delete_page=self.delete_page,
            write_evidence=self.evidence.append)

    def kb_state(self, c):
        s = self.kbs.get(c)
        if s is None:
            return provision.KbState(exists=False)
        return provision.KbState(True, s.get("system") is True,
                                 s.get("guide_version"),
                                 s.get("edition_digest"))

    def name_taken(self, c):
        return SYSTEM_KB_NAME in self.other_names.get(c, set())

    def create_kb(self, c):
        self.kbs[c] = {"system": True, "managed_by": "operator"}

    def set_markers(self, c, v, d):
        self.kbs[c].update(guide_version=v, edition_digest=d)

    def delete_kb(self, c):
        self.kbs.pop(c, None)
        self.pages.pop(c, None)

    def stage_page(self, digest, p):
        return f"/storage/{digest}/{p.ref}.md"

    def submit_page(self, c, tenant, p, uri):
        job = f"job-{len(self.submitted)}"
        self.submitted.append((c, tenant, p.ref))
        self._jobs[job] = (c, p.ref)
        return job

    def wait_jobs(self, tenant, jobs):
        out = {}
        for job in jobs:
            c, ref = self._jobs[job]
            if ref in self.fail_refs:
                out[job] = "failed"
            else:
                out[job] = "succeeded"
                self.pages.setdefault(c, set()).add(ref)
        return out

    def delete_page(self, c, ref):
        self.pages[c].discard(ref)


def _edition(features=FEATURES):
    return build_edition(good_tree(), features, "1.10.0")


def test_apply_creates_then_rerun_is_unchanged():
    store, edition = FakeStore(), _edition()
    report = provision.apply(store.ports(), edition, ["t1"],
                             operator="ops", tenant_id="ten")
    assert report.ok and report.results[0].outcome == "succeeded"
    assert report.results[0].created == 4
    assert store.kbs["t1"]["edition_digest"] == edition.digest
    submitted = len(store.submitted)
    again = provision.apply(store.ports(), edition, ["t1"], operator="ops",
                            tenant_id="ten")
    assert again.results[0].outcome == "unchanged"
    assert len(store.submitted) == submitted          # nothing ingested


def test_failure_keeps_the_previous_edition_and_a_rerun_resumes():
    store = FakeStore()
    old = _edition()
    provision.apply(store.ports(), old, ["t1"], operator="ops",
                    tenant_id="ten")
    new = _edition({**FEATURES, "AGENT_CRM_PRESENCE_TOOLS_ENABLED": True})
    store.fail_refs = {"en/presence"}
    failed = provision.apply(store.ports(), new, ["t1"], operator="ops",
                             tenant_id="ten")
    assert failed.results[0].outcome == "failed" and not failed.ok
    assert store.kbs["t1"]["edition_digest"] == old.digest   # marker kept
    store.fail_refs = set()
    resumed = provision.apply(store.ports(), new, ["t1"], operator="ops",
                              tenant_id="ten")
    assert resumed.results[0].outcome == "succeeded"
    assert store.kbs["t1"]["edition_digest"] == new.digest


def test_a_removed_page_is_deleted():
    store = FakeStore()
    provision.apply(store.ports(), _edition(), ["t1"], operator="ops",
                    tenant_id="ten")
    store.pages["t1"].add("it/retired-page")
    store.kbs["t1"]["edition_digest"] = "stale"
    report = provision.apply(store.ports(), _edition(), ["t1"],
                             operator="ops", tenant_id="ten")
    assert report.results[0].deleted == 1
    assert "it/retired-page" not in store.pages["t1"]


def test_reserved_name_or_foreign_id_blocks_the_collection():
    store = FakeStore(["t1", "t2"])
    store.other_names["t1"] = {SYSTEM_KB_NAME}
    store.kbs["t2"] = {"system": False}                 # a non-system KB
    report = provision.apply(store.ports(), _edition(), [], operator="ops",
                             tenant_id="ten", all_known=True)
    assert [r.outcome for r in report.results] == ["blocked", "blocked"]
    assert store.submitted == [] and "t1" not in store.kbs


def test_plan_writes_nothing():
    store = FakeStore(["t1"])
    report = provision.plan(store.ports(), _edition(), ["t1"])
    assert report.results[0].action == "create"
    assert store.kbs == {} and store.submitted == [] and store.evidence == []


def test_evidence_is_content_free():
    store = FakeStore()
    edition = _edition()
    provision.apply(store.ports(), edition, ["t1"], operator="ops",
                    tenant_id="ten")
    blob = json.dumps(store.evidence)
    for p in edition.pages:
        assert p.text.strip().splitlines()[-1] not in blob
        assert p.title not in blob
    rec = store.evidence[0]
    assert rec["operator"] == "ops" and rec["edition_digest"] == edition.digest
    assert rec["pages_created"] == 4


def test_operator_is_required():
    with pytest.raises(ValueError):
        provision.apply(FakeStore().ports(), _edition(), ["t1"], operator="",
                        tenant_id="ten")
    with pytest.raises(ValueError):
        provision.remove(FakeStore().ports(), ["t1"], operator="")


def test_remove_and_status():
    store = FakeStore(["t1", "t2"])
    edition = _edition()
    provision.apply(store.ports(), edition, ["t1"], operator="ops",
                    tenant_id="ten")
    rows = provision.status(store.ports(), [], all_known=True,
                            edition=edition)
    assert [(r["collection"], r["matches"]) for r in rows] == [
        ("t1", True), ("t2", False)]
    report = provision.remove(store.ports(), ["t1"], operator="ops")
    assert report.results[0].outcome == "succeeded" and "t1" not in store.kbs


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------

def _features_file():
    path = Path(tempfile.mkdtemp()) / "flags.env"
    path.write_text("AGENT_PLANE_HINT_ENABLED=true\n"
                    "AGENT_CRM_PRESENCE_TOOLS_ENABLED=false\n")
    return str(path)


def _run(argv, **kw):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = main(argv, **kw)
    return code, json.loads(buf.getvalue())


def test_cli_validate_prints_counts_and_digest_only():
    root = good_tree()
    code, out = _run(["validate", "--edition", str(root), "--version",
                      "1.10.0", "--features", _features_file()])
    assert code == 0 and out["valid"] and out["pages"] == 4
    assert out["stubs"] == 2 and len(out["edition_digest"]) == 64
    code, out = _run(["validate", "--edition", str(root), "--version",
                      "main", "--features", _features_file()])
    assert code == 2 and not out["valid"]


def test_cli_apply_needs_a_tenant_in_gateway_mode(monkeypatch):
    import retriva.product_guide.adapters as adapters
    monkeypatch.setattr(adapters, "default_tenant", lambda: None)
    code, out = _run(["apply", "--operator", "ops", "--edition",
                      str(good_tree()), "--version", "1.10.0",
                      "--features", _features_file(), "--collection", "t1"],
                     ports=FakeStore().ports())
    assert code == 2 and "--tenant" in out["error"]
    store = FakeStore()
    code, out = _run(["apply", "--operator", "ops", "--tenant", "ten",
                      "--edition", str(good_tree()), "--version", "1.10.0",
                      "--features", _features_file(), "--collection", "t1"],
                     ports=store.ports())
    assert code == 0 and out["ok"]
    assert {t for _, t, _ in store.submitted} == {"ten"}


# ---------------------------------------------------------------------------
# Real registry and staging adapters (no vector store)
# ---------------------------------------------------------------------------

@pytest.fixture
def isolated_registry():
    from retriva.infrastructure import registry_db as _mod
    saved = _mod._default_db
    tmp = tempfile.mkdtemp(prefix="retriva-guide-")
    _mod._default_db = _mod.RegistryDB(db_path=os.path.join(tmp, "r.db"))
    try:
        yield
    finally:
        _mod._default_db = saved


def test_registry_adapters(isolated_registry):
    from retriva.product_guide import adapters
    assert adapters.kb_state("t1").exists is False
    adapters.create_kb("t1")
    state = adapters.kb_state("t1")
    assert state.exists and state.is_system and state.edition_digest is None
    adapters.set_markers("t1", "1.10.0", "d" * 64)
    rec = KBRegistry().get(SYSTEM_KB_ID, collection_name="t1")
    assert rec.settings == {"system": True, "managed_by": "operator",
                            "guide_version": "1.10.0",
                            "edition_digest": "d" * 64}
    assert "t1" in adapters.list_collections()
    KBRegistry().create(kb_id="other", name=SYSTEM_KB_NAME,
                        collection_name="t2")
    assert adapters.name_taken("t2") and not adapters.name_taken("t1")
    # The same reserved id exists independently per collection (OP-30).
    adapters.create_kb("t3")
    assert adapters.kb_state("t3").exists


def test_stage_page_writes_under_the_shared_storage(monkeypatch):
    from retriva.config import settings
    from retriva.product_guide import adapters
    tmp = tempfile.mkdtemp()
    monkeypatch.setattr(settings, "storage_path", tmp)
    edition = _edition()
    built = edition.pages[0]
    path = adapters.stage_page(edition.digest, built)
    assert path.startswith(os.path.join(tmp, "product-guide", "editions",
                                        edition.digest))
    assert Path(path).read_text(encoding="utf-8") == built.text


def test_submit_document_job_forwards_the_logical_ref(monkeypatch):
    """The stable logical reference reaches the knowledge pipeline, so a
    changed page is a new version of the same document (Spec 028)."""
    from retriva.ingestion_api import durable_jobs
    captured = {}

    class Pipeline:
        def begin_document(self, **kw):
            captured.update(kw)

    service = SimpleNamespace(submit=lambda **kw: SimpleNamespace(id="j1"))
    monkeypatch.setattr(durable_jobs, "jobs_service", lambda: service)
    monkeypatch.setattr(durable_jobs, "_register_knowledge",
                        lambda svc, **kw: kw["begin"](Pipeline()))
    monkeypatch.setattr(durable_jobs, "_dispatch_submitted",
                        lambda *a, **k: SimpleNamespace(knowledge=None))
    monkeypatch.setattr(durable_jobs, "_fingerprint_source", lambda uri: "fp")
    durable_jobs.submit_document_job(
        tenant_id="ten", source_uri="/x.md", content_type="text/markdown",
        user_metadata=None, parser_hint=None, kb_id=SYSTEM_KB_ID,
        collection_name="t1", logical_ref="retriva-guide/it/chat-plane")
    assert captured["logical_ref"] == "retriva-guide/it/chat-plane"
