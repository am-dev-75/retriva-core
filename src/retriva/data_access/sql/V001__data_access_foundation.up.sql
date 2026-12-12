-- SPDX-License-Identifier: Apache-2.0
-- Spec 053 / ADR-052: audit of the assistant's read-only queries.
-- Tenant-isolated by forced row-level security keyed on
-- app.current_tenant (the Core convention, Spec 025).  The audit holds
-- the SQL text and counters, never result values (spec I-10, §10).
-- The workspace run record arrives with Phase 3 (V002).

CREATE SCHEMA IF NOT EXISTS data_access AUTHORIZATION retriva_migrator;
ALTER SCHEMA data_access OWNER TO retriva_migrator;

CREATE TABLE IF NOT EXISTS data_access.query_audit (
    query_id        TEXT PRIMARY KEY
        CHECK (query_id ~ '^q_[0-9a-f]{32}$'),
    tenant_id       TEXT NOT NULL,
    principal       TEXT NOT NULL
        CHECK (char_length(principal) BETWEEN 1 AND 256),
    session_id      TEXT
        CHECK (session_id IS NULL
               OR char_length(session_id) BETWEEN 1 AND 128),
    correlation_id  TEXT
        CHECK (correlation_id IS NULL
               OR char_length(correlation_id) BETWEEN 1 AND 128),
    sql_text        TEXT NOT NULL
        CHECK (char_length(sql_text) BETWEEN 1 AND 20000),
    views           TEXT[] NOT NULL DEFAULT '{}',
    purpose         TEXT
        CHECK (purpose IS NULL OR char_length(purpose) <= 200),
    outcome         TEXT NOT NULL
        CHECK (outcome ~ '^[A-Z_]{2,40}$'),
    row_count       INTEGER CHECK (row_count IS NULL OR row_count >= 0),
    truncated       BOOLEAN NOT NULL DEFAULT false,
    saved_attachment_id TEXT
        CHECK (saved_attachment_id IS NULL
               OR char_length(saved_attachment_id) <= 64),
    duration_ms     INTEGER CHECK (duration_ms IS NULL OR duration_ms >= 0),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_query_audit_tenant_created
    ON data_access.query_audit (tenant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_query_audit_session
    ON data_access.query_audit (tenant_id, session_id, created_at DESC);

ALTER TABLE data_access.query_audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE data_access.query_audit FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON data_access.query_audit
    FOR ALL
    USING (tenant_id = current_setting('app.current_tenant', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant', true));

-- Runtime grants: retriva_core only (PUBLIC, and in particular the
-- assistant's reader role, receive nothing).  Audit rows are
-- append-only for the runtime.
REVOKE ALL ON SCHEMA data_access FROM PUBLIC;
REVOKE ALL ON data_access.query_audit FROM PUBLIC;
GRANT USAGE ON SCHEMA data_access TO retriva_core;
GRANT SELECT, INSERT ON data_access.query_audit TO retriva_core;
