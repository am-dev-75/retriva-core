# Conversation store (`core.chat`) — operations

Spec 042 / ADR-046. The persistent chat history lives in the Core-owned
PostgreSQL schema `chat`, applied as the `core.chat` migration stream by
the Core migration one-shot (no Compose change).

## Tables

| Table | Holds | Runtime (`retriva_core`) |
|---|---|---|
| `chat.conversations` | one row per conversation, owner, lifecycle, retention clock | SELECT, INSERT, UPDATE |
| `chat.messages` | user and assistant turns, append-only by sequence | SELECT, INSERT, UPDATE |
| `chat.message_resource_refs` | typed references of a turn (closed vocabulary) | SELECT, INSERT |
| `chat.conversation_summaries` | versioned summaries (none generated initially) | SELECT, INSERT, UPDATE |
| `chat.context_resets` | "start over" markers for the model context | SELECT, INSERT |
| `chat.retention_events` | content-free lifecycle audit | SELECT, INSERT |
| `chat.purge_receipts` | purge receipts (Phase 6) | SELECT, INSERT |

Every table forces row-level security keyed on `app.current_tenant`; an
unset tenant sees and writes nothing. The runtime role never deletes:
physical removal is the purge path on the migrator connection with
`app.chat_privileged_purge` (Phase 6).

## Verify

```bash
python -m retriva.chat_history verify
```

Checks schema and table ownership (migrator), forced RLS and the tenant
policy on every table, the exact runtime grants and nothing for PUBLIC.
Exit status 0 when every check passes. It prints names and counts only.

## Inspection without content

Operators may inspect metadata, never message bodies (D-19):

```sql
SELECT lifecycle_state, count(*) FROM chat.conversations GROUP BY 1;
SELECT role, status, count(*) FROM chat.messages GROUP BY 1, 2;
SELECT action, count(*) FROM chat.retention_events GROUP BY 1;
```

Run them on the migrator connection with
`SET LOCAL app.chat_privileged_purge = 'granted'` inside a transaction,
or as the runtime role with `app.current_tenant` set for one tenant.

## Backup and restore

The schema is part of the platform database backup. A restored backup
may contain conversations deleted after the backup was taken; they stay
until the backup's own retention ends (disclosed deletion lag, §16). After
a restore, run the verifier and the migration `verify`.

## Downgrade

`core.chat` V001 down drops the schema. It requires
`--confirm-destructive` and refuses with `CHAT_DOWNGRADE_REFUSED` while
any conversation exists; conversations leave only through the purge
path.
