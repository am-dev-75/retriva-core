# SPDX-License-Identifier: Apache-2.0
"""Domain verifier of the ``chat`` schema (Spec 042 §7, Phase 1.5).

Read-only checks on the migrator connection: every table forces RLS and
has the tenant policy, the migrator owns everything, the runtime role
has exactly the declared privileges (no DELETE, no TRUNCATE) and PUBLIC
has none.  Content-free: reports names and counts only.
"""

from __future__ import annotations

from typing import Dict, List

import psycopg2

TABLES = ("conversations", "messages", "message_resource_refs",
          "conversation_summaries", "purge_receipts", "retention_events",
          "context_resets")

RUNTIME_PRIVILEGES = {
    "conversations": {"SELECT", "INSERT", "UPDATE"},
    "messages": {"SELECT", "INSERT", "UPDATE"},
    "conversation_summaries": {"SELECT", "INSERT", "UPDATE"},
    "message_resource_refs": {"SELECT", "INSERT"},
    "purge_receipts": {"SELECT", "INSERT"},
    "retention_events": {"SELECT", "INSERT"},
    "context_resets": {"SELECT", "INSERT"},
}


def verify_chat_store(settings) -> Dict:
    conn = psycopg2.connect(**settings.connection_kwargs("migrator"))
    checks: List[Dict] = []
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT nspowner::regrole::text FROM pg_namespace "
                        "WHERE nspname = 'chat'")
            row = cur.fetchone()
            checks.append({"check": "chat_schema_owned_by_migrator",
                           "ok": bool(row) and row[0] == "retriva_migrator",
                           "detail": row[0] if row else "missing"})
            cur.execute(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
                "c.relowner::regrole::text FROM pg_class c JOIN "
                "pg_namespace n ON n.oid = c.relnamespace WHERE "
                "n.nspname = 'chat' AND c.relkind = 'r'")
            tables = {r[0]: r[1:] for r in cur.fetchall()}
            missing = sorted(set(TABLES) - set(tables))
            unforced = sorted(t for t, (on, forced, _) in tables.items()
                              if not (on and forced))
            foreign_owner = sorted(t for t, (_, _, owner) in tables.items()
                                   if owner != "retriva_migrator")
            checks.append({"check": "chat_tables_present",
                           "ok": not missing,
                           "detail": f"missing={missing}"})
            checks.append({"check": "chat_rls_forced", "ok": not unforced,
                           "detail": f"unforced={unforced}"})
            checks.append({"check": "chat_tables_owned_by_migrator",
                           "ok": not foreign_owner,
                           "detail": f"other_owner={foreign_owner}"})
            cur.execute(
                "SELECT tablename FROM pg_policies WHERE schemaname = 'chat' "
                "AND policyname = 'tenant_isolation' "
                "AND qual LIKE '%app.current_tenant%' "
                "AND with_check LIKE '%app.current_tenant%'")
            with_policy = {r[0] for r in cur.fetchall()}
            no_policy = sorted(set(TABLES) - with_policy)
            checks.append({"check": "chat_tenant_policies",
                           "ok": not no_policy,
                           "detail": f"missing={no_policy}"})
            cur.execute(
                "SELECT table_name, grantee, privilege_type FROM "
                "information_schema.role_table_grants WHERE "
                "table_schema = 'chat' AND grantee IN ('retriva_core', "
                "'PUBLIC')")
            grants: Dict[str, Dict[str, set]] = {}
            for table, grantee, priv in cur.fetchall():
                grants.setdefault(grantee, {}).setdefault(table, set()).add(
                    priv)
            runtime = grants.get("retriva_core", {})
            drift = sorted(
                f"{t}:{sorted(runtime.get(t, set()) ^ want)}"
                for t, want in RUNTIME_PRIVILEGES.items()
                if runtime.get(t, set()) != want)
            checks.append({"check": "chat_runtime_grants_exact",
                           "ok": not drift, "detail": f"drift={drift}"})
            checks.append({"check": "chat_public_has_nothing",
                           "ok": not grants.get("PUBLIC"),
                           "detail": f"public={sorted(grants.get('PUBLIC', {}))}"})
    finally:
        conn.close()
    return {"ok": all(c["ok"] for c in checks), "checks": checks}
