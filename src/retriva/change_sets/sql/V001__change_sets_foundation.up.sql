-- Spec 052 / ADR-051: draft-then-commit change sets.
-- Tenant-isolated by forced row-level security keyed on
-- app.current_tenant (the Core convention, Spec 025).  The only
-- cross-tenant operation (expiry) runs on the migrator connection with
-- the controlled GUC app.change_sets_privileged_expiry.

CREATE SCHEMA IF NOT EXISTS change_sets AUTHORIZATION retriva_migrator;
ALTER SCHEMA change_sets OWNER TO retriva_migrator;

CREATE TABLE IF NOT EXISTS change_sets.sets (
    change_set_id     TEXT PRIMARY KEY
        CHECK (change_set_id ~ '^cs_[0-9a-f]{32}$'),
    tenant_id         TEXT NOT NULL,
    session_id        TEXT NOT NULL
        CHECK (char_length(session_id) BETWEEN 1 AND 128),
    created_by        TEXT NOT NULL
        CHECK (char_length(created_by) BETWEEN 1 AND 256),
    status            TEXT NOT NULL
        CHECK (status IN ('OPEN', 'COMMITTING', 'COMMITTED',
                          'PARTIALLY_COMMITTED', 'DISCARDED',
                          'EXPIRED', 'FAILED')),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at        TIMESTAMPTZ NOT NULL,
    committed_by      TEXT
        CHECK (committed_by IS NULL
               OR char_length(committed_by) BETWEEN 1 AND 256),
    committed_at      TIMESTAMPTZ,
    last_commit_hash  TEXT
        CHECK (last_commit_hash IS NULL
               OR last_commit_hash ~ '^[0-9a-f]{64}$'),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- At most one live (OPEN or COMMITTING) change set per chat session.
CREATE UNIQUE INDEX IF NOT EXISTS uq_change_sets_live_session
    ON change_sets.sets (tenant_id, session_id)
    WHERE status IN ('OPEN', 'COMMITTING');
CREATE INDEX IF NOT EXISTS idx_change_sets_expiry
    ON change_sets.sets (expires_at)
    WHERE status = 'OPEN';
CREATE INDEX IF NOT EXISTS idx_change_sets_tenant_created
    ON change_sets.sets (tenant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS change_sets.items (
    item_id              TEXT PRIMARY KEY
        CHECK (item_id ~ '^ci_[0-9a-f]{32}$'),
    change_set_id        TEXT NOT NULL
        REFERENCES change_sets.sets (change_set_id) ON DELETE CASCADE,
    tenant_id            TEXT NOT NULL,
    position             INTEGER NOT NULL CHECK (position >= 1),
    operation_id         TEXT NOT NULL
        CHECK (operation_id ~ '^[a-z][a-z0-9_]{0,31}\.[a-z][a-z0-9_]{0,63}$'),
    title                TEXT NOT NULL
        CHECK (char_length(title) BETWEEN 1 AND 300),
    args                 JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (octet_length(args::text) <= 16384),
    preview              JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (octet_length(preview::text) <= 65536),
    preconditions        JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (octet_length(preconditions::text) <= 8192),
    target_label         TEXT
        CHECK (target_label IS NULL OR char_length(target_label) <= 300),
    warnings             JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (octet_length(warnings::text) <= 8192),
    permission           TEXT NOT NULL
        CHECK (permission ~ '^[a-z][a-z0-9_]{0,31}:[A-Z][A-Z0-9_]{0,63}$'),
    effect               TEXT NOT NULL
        CHECK (effect IN ('STATE_CHANGE', 'STAGING', 'PAID_COMPUTE')),
    destructive          BOOLEAN NOT NULL,
    reversibility        TEXT NOT NULL
        CHECK (reversibility IN ('REVERSIBLE', 'COMPENSABLE',
                                 'IRREVERSIBLE')),
    proposer_id          TEXT NOT NULL
        CHECK (char_length(proposer_id) BETWEEN 1 AND 256),
    can_commit_proposer  BOOLEAN NOT NULL,
    result               TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (result IN ('PENDING', 'APPLIED', 'STALE', 'DENIED',
                          'FAILED')),
    result_detail        TEXT NOT NULL DEFAULT ''
        CHECK (octet_length(result_detail) <= 512),
    result_data          JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (octet_length(result_data::text) <= 16384),
    committed_by         TEXT
        CHECK (committed_by IS NULL
               OR char_length(committed_by) BETWEEN 1 AND 256),
    resolved_at          TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_change_set_items_position UNIQUE (change_set_id, position)
);

CREATE INDEX IF NOT EXISTS idx_change_set_items_set
    ON change_sets.items (change_set_id, position);

ALTER TABLE change_sets.sets  ENABLE ROW LEVEL SECURITY;
ALTER TABLE change_sets.items ENABLE ROW LEVEL SECURITY;
ALTER TABLE change_sets.sets  FORCE ROW LEVEL SECURITY;
ALTER TABLE change_sets.items FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON change_sets.sets
    FOR ALL
    USING (tenant_id = current_setting('app.current_tenant', true)
           OR current_setting('app.change_sets_privileged_expiry', true)
              = 'granted')
    WITH CHECK (tenant_id = current_setting('app.current_tenant', true)
                OR current_setting('app.change_sets_privileged_expiry', true)
                   = 'granted');

CREATE POLICY tenant_isolation ON change_sets.items
    FOR ALL
    USING (tenant_id = current_setting('app.current_tenant', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant', true));

-- Runtime grants: retriva_core only (PUBLIC receives nothing).
GRANT USAGE ON SCHEMA change_sets TO retriva_core;
GRANT SELECT, INSERT, UPDATE ON change_sets.sets TO retriva_core;
-- Items: DELETE only for removing a PENDING item before commit.
GRANT SELECT, INSERT, UPDATE, DELETE ON change_sets.items TO retriva_core;
