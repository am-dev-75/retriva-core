-- SPDX-License-Identifier: Apache-2.0
--
-- Spec 053 (ADR-052) core.data_access V002: one row per workspace run
-- (§7, §10; acceptance A-28).  The row holds the code (text and hash),
-- the inputs with their hashes, the declared and produced outputs, the
-- outcome and the runtime digest.  Program stdout and stderr are never
-- stored: they go to the model only.

CREATE TABLE IF NOT EXISTS data_access.workspace_runs (
    run_id            TEXT PRIMARY KEY
        CHECK (run_id ~ '^w_[0-9a-f]{32}$'),
    tenant_id         TEXT NOT NULL,
    principal         TEXT NOT NULL
        CHECK (char_length(principal) BETWEEN 1 AND 256),
    session_id        TEXT NOT NULL
        CHECK (char_length(session_id) BETWEEN 1 AND 128),
    correlation_id    TEXT
        CHECK (correlation_id IS NULL
               OR char_length(correlation_id) <= 128),
    purpose           TEXT CHECK (purpose IS NULL OR char_length(purpose) <= 200),
    code_text         TEXT NOT NULL
        CHECK (char_length(code_text) BETWEEN 1 AND 100000),
    code_sha256       TEXT NOT NULL CHECK (code_sha256 ~ '^[0-9a-f]{64}$'),
    inputs            JSONB NOT NULL DEFAULT '[]'::jsonb,
    declared_outputs  TEXT[] NOT NULL DEFAULT '{}',
    outputs           JSONB NOT NULL DEFAULT '[]'::jsonb,
    status            TEXT NOT NULL
        CHECK (status IN ('RUNNING', 'SUCCEEDED', 'FAILED', 'TIMED_OUT',
                          'UNAVAILABLE')),
    limit_hit         TEXT
        CHECK (limit_hit IS NULL OR limit_hit IN (
            'wall_time', 'cpu_time', 'memory', 'processes', 'output')),
    exit_code         INTEGER,
    runtime_digest    TEXT,
    duration_ms       INTEGER CHECK (duration_ms IS NULL OR duration_ms >= 0),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at       TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_workspace_runs_tenant_created
    ON data_access.workspace_runs (tenant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_workspace_runs_session
    ON data_access.workspace_runs (tenant_id, session_id, created_at DESC);

ALTER TABLE data_access.workspace_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE data_access.workspace_runs FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON data_access.workspace_runs
    USING (tenant_id = current_setting('app.current_tenant', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant', true));

REVOKE ALL ON data_access.workspace_runs FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON data_access.workspace_runs TO retriva_core;
