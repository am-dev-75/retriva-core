-- SPDX-License-Identifier: Apache-2.0
-- Spec 042 (ADR-046) Phase 1: core.chat V001, the persistent
-- conversation store.  PostgreSQL is the conversation authority (D-1).
-- Every table carries tenant_id, forced row-level security keyed on
-- app.current_tenant (fail closed when unset) and same-tenant composite
-- foreign keys.  The runtime role retriva_core never deletes; the
-- controlled purge path (Phase 6) runs on the migrator connection with
-- the GUC app.chat_privileged_purge.

CREATE SCHEMA IF NOT EXISTS chat AUTHORIZATION retriva_migrator;
ALTER SCHEMA chat OWNER TO retriva_migrator;

CREATE TABLE IF NOT EXISTS chat.conversations (
    tenant_id              TEXT NOT NULL
        CHECK (char_length(tenant_id) BETWEEN 1 AND 128),
    conversation_id        TEXT NOT NULL
        CHECK (conversation_id ~ '^conv_[0-9a-f]{32}$'),
    owner_principal_id     TEXT NOT NULL
        CHECK (char_length(owner_principal_id) BETWEEN 1 AND 256),
    title                  TEXT
        CHECK (title IS NULL OR char_length(title) BETWEEN 1 AND 200),
    title_source           TEXT NOT NULL DEFAULT 'none'
        CHECK (title_source IN ('none', 'derived', 'manual')),
    lifecycle_state        TEXT NOT NULL DEFAULT 'active'
        CHECK (lifecycle_state IN ('active', 'archived', 'expired',
                                   'deleted')),
    history_policy_version TEXT NOT NULL
        CHECK (char_length(history_policy_version) BETWEEN 1 AND 32),
    summary_version        INTEGER NOT NULL DEFAULT 0
        CHECK (summary_version >= 0),
    default_kb_context     JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (octet_length(default_kb_context::text) <= 4096),
    retention_days         INTEGER NOT NULL DEFAULT 90
        CHECK (retention_days BETWEEN 1 AND 365),
    message_count          INTEGER NOT NULL DEFAULT 0
        CHECK (message_count >= 0),
    next_sequence          BIGINT NOT NULL DEFAULT 1
        CHECK (next_sequence >= 1),
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_user_activity_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at             TIMESTAMPTZ NOT NULL,
    purge_after            TIMESTAMPTZ,
    deleted_at             TIMESTAMPTZ,
    row_version            INTEGER NOT NULL DEFAULT 1
        CHECK (row_version >= 1),
    PRIMARY KEY (tenant_id, conversation_id),
    CONSTRAINT chat_conversations_deleted_consistency CHECK (
        (lifecycle_state = 'deleted')
        = (deleted_at IS NOT NULL AND purge_after IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS idx_chat_conversations_owner_recent
    ON chat.conversations (tenant_id, owner_principal_id,
                           last_user_activity_at DESC, conversation_id);
CREATE INDEX IF NOT EXISTS idx_chat_conversations_expiry
    ON chat.conversations (expires_at)
    WHERE lifecycle_state IN ('active', 'archived');
CREATE INDEX IF NOT EXISTS idx_chat_conversations_purge
    ON chat.conversations (purge_after)
    WHERE lifecycle_state = 'deleted';

CREATE TABLE IF NOT EXISTS chat.messages (
    tenant_id                     TEXT NOT NULL,
    message_id                    TEXT NOT NULL
        CHECK (message_id ~ '^msg_[0-9a-f]{32}$'),
    conversation_id               TEXT NOT NULL,
    sequence_number               BIGINT NOT NULL
        CHECK (sequence_number >= 1),
    role                          TEXT NOT NULL
        CHECK (role IN ('user', 'assistant', 'tool', 'system_context')),
    content                       TEXT
        CHECK (content IS NULL OR octet_length(content) <= 32768),
    content_sha256                TEXT
        CHECK (content_sha256 IS NULL
               OR content_sha256 ~ '^[0-9a-f]{64}$'),
    structured_payload            JSONB
        CHECK (structured_payload IS NULL
               OR octet_length(structured_payload::text) <= 16384),
    status                        TEXT NOT NULL
        CHECK (status IN ('pending', 'streaming', 'complete', 'failed',
                          'cancelled')),
    error_code                    TEXT
        CHECK (error_code IS NULL
               OR error_code ~ '^[A-Z][A-Z0-9_]{0,63}$'),
    actor_type                    TEXT NOT NULL
        CHECK (actor_type IN ('user', 'assistant', 'system')),
    actor_id                      TEXT
        CHECK (actor_id IS NULL OR char_length(actor_id) <= 256),
    model_provider                TEXT
        CHECK (model_provider IS NULL OR char_length(model_provider) <= 64),
    model_id                      TEXT
        CHECK (model_id IS NULL OR char_length(model_id) <= 128),
    prompt_version                TEXT
        CHECK (prompt_version IS NULL OR char_length(prompt_version) <= 64),
    kb_ids_snapshot               JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(kb_ids_snapshot) = 'array'
               AND octet_length(kb_ids_snapshot::text) <= 4096),
    metadata_filters_snapshot     JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(metadata_filters_snapshot) = 'array'
               AND octet_length(metadata_filters_snapshot::text) <= 4096),
    metadata_filter_mode_snapshot TEXT
        CHECK (metadata_filter_mode_snapshot IS NULL
               OR metadata_filter_mode_snapshot IN ('soft', 'hard')),
    turn_context                  JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (octet_length(turn_context::text) <= 4096),
    token_count                   INTEGER CHECK (token_count >= 0),
    character_count               INTEGER CHECK (character_count >= 0),
    redaction_state               TEXT NOT NULL DEFAULT 'none'
        CHECK (redaction_state IN ('none', 'redacted')),
    completion_of_message_id      TEXT,
    client_idempotency_key        TEXT
        CHECK (client_idempotency_key IS NULL
               OR client_idempotency_key ~ '^[A-Za-z0-9_.:-]{8,128}$'),
    idempotency_fingerprint       TEXT
        CHECK (idempotency_fingerprint IS NULL
               OR idempotency_fingerprint ~ '^[0-9a-f]{64}$'),
    lease_expires_at              TIMESTAMPTZ,
    audit_correlation_id          TEXT
        CHECK (audit_correlation_id IS NULL
               OR char_length(audit_correlation_id) <= 128),
    created_at                    TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at                  TIMESTAMPTZ,
    PRIMARY KEY (tenant_id, message_id),
    UNIQUE (tenant_id, conversation_id, sequence_number),
    UNIQUE (tenant_id, conversation_id, client_idempotency_key),
    UNIQUE (tenant_id, completion_of_message_id),
    FOREIGN KEY (tenant_id, conversation_id)
        REFERENCES chat.conversations (tenant_id, conversation_id)
        ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id, completion_of_message_id)
        REFERENCES chat.messages (tenant_id, message_id),
    CONSTRAINT chat_messages_user_shape CHECK (
        role <> 'user' OR (status = 'complete' AND content IS NOT NULL
                           AND completion_of_message_id IS NULL)),
    CONSTRAINT chat_messages_assistant_shape CHECK (
        role <> 'assistant' OR completion_of_message_id IS NOT NULL),
    CONSTRAINT chat_messages_complete_has_time CHECK (
        status NOT IN ('complete', 'failed', 'cancelled')
        OR completed_at IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_conversation
    ON chat.messages (tenant_id, conversation_id, sequence_number);
CREATE INDEX IF NOT EXISTS idx_chat_messages_open_lease
    ON chat.messages (lease_expires_at)
    WHERE status IN ('pending', 'streaming');

-- Typed references of a turn (R2-4): a closed vocabulary per release.
CREATE TABLE IF NOT EXISTS chat.message_resource_refs (
    tenant_id      TEXT NOT NULL,
    ref_id         TEXT NOT NULL CHECK (ref_id ~ '^ref_[0-9a-f]{32}$'),
    message_id     TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    tool_name      TEXT CHECK (tool_name IS NULL
                               OR tool_name ~ '^[a-z][a-z0-9_]{0,95}$'),
    call_id        TEXT CHECK (call_id IS NULL OR char_length(call_id) <= 128),
    resource_type  TEXT NOT NULL CHECK (resource_type IN (
        'organization', 'import_batch', 'import_row', 'campaign',
        'campaign_history_batch', 'change_set', 'change_set_item',
        'acp_version', 'cohort_version', 'enrichment_job', 'attachment',
        'artifact', 'query', 'workspace_run', 'job')),
    resource_id    TEXT NOT NULL
        CHECK (char_length(resource_id) BETWEEN 1 AND 128),
    safe_summary   JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (octet_length(safe_summary::text) <= 4096),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, ref_id),
    FOREIGN KEY (tenant_id, message_id)
        REFERENCES chat.messages (tenant_id, message_id)
        ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id, conversation_id)
        REFERENCES chat.conversations (tenant_id, conversation_id)
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_chat_refs_message
    ON chat.message_resource_refs (tenant_id, message_id);
CREATE INDEX IF NOT EXISTS idx_chat_refs_conversation
    ON chat.message_resource_refs (tenant_id, conversation_id, created_at);

CREATE TABLE IF NOT EXISTS chat.conversation_summaries (
    tenant_id              TEXT NOT NULL,
    summary_id             TEXT NOT NULL
        CHECK (summary_id ~ '^sum_[0-9a-f]{32}$'),
    conversation_id        TEXT NOT NULL,
    version                INTEGER NOT NULL CHECK (version >= 1),
    source_first_sequence  BIGINT NOT NULL,
    source_last_sequence   BIGINT NOT NULL,
    source_message_hashes  JSONB NOT NULL
        CHECK (jsonb_typeof(source_message_hashes) = 'array'),
    summary_text           TEXT NOT NULL
        CHECK (octet_length(summary_text) <= 32768),
    summary_sha256         TEXT NOT NULL
        CHECK (summary_sha256 ~ '^[0-9a-f]{64}$'),
    status                 TEXT NOT NULL
        CHECK (status IN ('PENDING', 'READY', 'FAILED', 'SUPERSEDED')),
    invalidated_reason     TEXT
        CHECK (invalidated_reason IS NULL
               OR invalidated_reason ~ '^[A-Z][A-Z0-9_]{0,63}$'),
    generated_by           TEXT NOT NULL
        CHECK (char_length(generated_by) BETWEEN 1 AND 64),
    prompt_version         TEXT NOT NULL
        CHECK (char_length(prompt_version) BETWEEN 1 AND 64),
    model_provider         TEXT,
    model_id               TEXT,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    superseded_at          TIMESTAMPTZ,
    PRIMARY KEY (tenant_id, summary_id),
    UNIQUE (tenant_id, conversation_id, version),
    FOREIGN KEY (tenant_id, conversation_id)
        REFERENCES chat.conversations (tenant_id, conversation_id)
        ON DELETE RESTRICT,
    CHECK (source_first_sequence <= source_last_sequence)
);

CREATE TABLE IF NOT EXISTS chat.purge_receipts (
    tenant_id          TEXT NOT NULL,
    purge_receipt_id   TEXT NOT NULL
        CHECK (purge_receipt_id ~ '^prg_[0-9a-f]{32}$'),
    conversation_id    TEXT NOT NULL,
    status             TEXT NOT NULL
        CHECK (status IN ('PENDING', 'RUNNING', 'COMPLETE', 'FAILED')),
    attempt_count      INTEGER NOT NULL DEFAULT 0
        CHECK (attempt_count >= 0),
    last_error_code    TEXT
        CHECK (last_error_code IS NULL
               OR last_error_code ~ '^[A-Z][A-Z0-9_]{0,63}$'),
    counts             JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (octet_length(counts::text) <= 1024),
    started_at         TIMESTAMPTZ,
    completed_at       TIMESTAMPTZ,
    PRIMARY KEY (tenant_id, purge_receipt_id),
    UNIQUE (tenant_id, conversation_id)
);

-- Content-free audit of conversation lifecycle actions (§16, §24).
CREATE TABLE IF NOT EXISTS chat.retention_events (
    tenant_id           TEXT NOT NULL,
    retention_event_id  TEXT NOT NULL
        CHECK (retention_event_id ~ '^rev_[0-9a-f]{32}$'),
    conversation_id     TEXT,
    action              TEXT NOT NULL CHECK (action IN (
        'create', 'rename', 'archive', 'unarchive', 'expire',
        'soft_delete', 'purge', 'export', 'reset_context',
        'idempotent_replay', 'idempotency_conflict', 'lease_expired')),
    actor_type          TEXT NOT NULL
        CHECK (actor_type IN ('user', 'system')),
    actor_id            TEXT CHECK (actor_id IS NULL
                                    OR char_length(actor_id) <= 256),
    reason_code         TEXT NOT NULL
        CHECK (reason_code ~ '^[A-Z][A-Z0-9_]{0,63}$'),
    metadata            JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (octet_length(metadata::text) <= 4096),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, retention_event_id)
);

CREATE INDEX IF NOT EXISTS idx_chat_retention_events_conversation
    ON chat.retention_events (tenant_id, conversation_id, created_at);

-- Context reset markers (POST /reset-context): history assembly starts
-- after the latest marker; the visible transcript is untouched (I8).
CREATE TABLE IF NOT EXISTS chat.context_resets (
    tenant_id           TEXT NOT NULL,
    reset_id            TEXT NOT NULL CHECK (reset_id ~ '^rst_[0-9a-f]{32}$'),
    conversation_id     TEXT NOT NULL,
    after_sequence      BIGINT NOT NULL CHECK (after_sequence >= 0),
    created_by          TEXT NOT NULL
        CHECK (char_length(created_by) BETWEEN 1 AND 256),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, reset_id),
    FOREIGN KEY (tenant_id, conversation_id)
        REFERENCES chat.conversations (tenant_id, conversation_id)
        ON DELETE RESTRICT
);

-- Forced row-level security on every table.  The purge policy is the
-- only cross-tenant path and needs the migrator plus the GUC.
DO $$
DECLARE
    _t TEXT;
BEGIN
    FOREACH _t IN ARRAY ARRAY['conversations', 'messages',
        'message_resource_refs', 'conversation_summaries',
        'purge_receipts', 'retention_events', 'context_resets']
    LOOP
        EXECUTE format('ALTER TABLE chat.%I ENABLE ROW LEVEL SECURITY', _t);
        EXECUTE format('ALTER TABLE chat.%I FORCE ROW LEVEL SECURITY', _t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON chat.%I FOR ALL '
            'USING (tenant_id = current_setting(''app.current_tenant'', true)) '
            'WITH CHECK (tenant_id = current_setting(''app.current_tenant'', true))',
            _t);
        EXECUTE format(
            'CREATE POLICY privileged_purge ON chat.%I FOR ALL '
            'TO retriva_migrator '
            'USING (current_setting(''app.chat_privileged_purge'', true) = ''granted'') '
            'WITH CHECK (current_setting(''app.chat_privileged_purge'', true) = ''granted'')',
            _t);
    END LOOP;
END
$$;

-- Runtime grants: retriva_core only; PUBLIC receives nothing; no DELETE
-- and no TRUNCATE for the runtime (I7).
REVOKE ALL ON ALL TABLES IN SCHEMA chat FROM PUBLIC;
GRANT USAGE ON SCHEMA chat TO retriva_core;
GRANT SELECT, INSERT, UPDATE ON chat.conversations TO retriva_core;
GRANT SELECT, INSERT, UPDATE ON chat.messages TO retriva_core;
GRANT SELECT, INSERT, UPDATE ON chat.conversation_summaries TO retriva_core;
GRANT SELECT, INSERT ON chat.message_resource_refs TO retriva_core;
GRANT SELECT, INSERT ON chat.purge_receipts TO retriva_core;
GRANT SELECT, INSERT ON chat.retention_events TO retriva_core;
GRANT SELECT, INSERT ON chat.context_resets TO retriva_core;
