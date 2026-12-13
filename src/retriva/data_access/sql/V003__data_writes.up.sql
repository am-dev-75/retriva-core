-- SPDX-License-Identifier: Apache-2.0
-- Spec 056 / ADR-053: generic data writes, previewed and committed.
--
-- write_row_changes: every row a generic write changes, before and
--   after, recorded by data_access.capture_row_change() (an AFTER ROW
--   trigger each module installs on its declared writable tables).  It
--   records only when app.data_write_item is set in the transaction;
--   every other write to those tables is untouched.  A preview's rows
--   vanish with its rolled-back transaction; a commit's rows stay as
--   the audit detail.
-- write_audit: one row per committed generic write.
-- data_access.prepare_written_row(): a BEFORE ROW trigger, same
--   condition, that fills what the statement may not set: the row id,
--   the tenant, placeholders for derived NOT NULL columns (replaced by
--   the module's derivation step in the same transaction) and the
--   provenance stamps.  Configured per table by a JSON argument.
--
-- Both tables force RLS keyed on app.current_tenant.  The capture
-- function runs as retriva_data_write_capture (INSERT on the capture
-- table only); the generic statement's role never reaches either
-- table.

CREATE TABLE IF NOT EXISTS data_access.write_row_changes (
    change_seq   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id    TEXT NOT NULL,
    write_id     TEXT NOT NULL CHECK (write_id ~ '^w_[0-9a-f]{32}$'),
    table_name   TEXT NOT NULL CHECK (char_length(table_name) <= 130),
    operation    TEXT NOT NULL
        CHECK (operation IN ('INSERT', 'UPDATE', 'DELETE')),
    row_before   JSONB,
    row_after    JSONB,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_write_row_changes_write
    ON data_access.write_row_changes (tenant_id, write_id, change_seq);

CREATE TABLE IF NOT EXISTS data_access.write_audit (
    write_id       TEXT PRIMARY KEY CHECK (write_id ~ '^w_[0-9a-f]{32}$'),
    tenant_id      TEXT NOT NULL,
    item_id        TEXT NOT NULL CHECK (char_length(item_id) <= 64),
    change_set_id  TEXT NOT NULL CHECK (char_length(change_set_id) <= 64),
    proposer       TEXT NOT NULL CHECK (char_length(proposer) <= 256),
    committer      TEXT NOT NULL CHECK (char_length(committer) <= 256),
    preview_hash   TEXT NOT NULL CHECK (char_length(preview_hash) <= 128),
    sql_text       TEXT NOT NULL CHECK (char_length(sql_text) <= 20000),
    purpose        TEXT NOT NULL CHECK (char_length(purpose) <= 200),
    tables         TEXT[] NOT NULL,
    row_count      INTEGER NOT NULL CHECK (row_count >= 0),
    digest         TEXT NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, item_id)
);
CREATE INDEX IF NOT EXISTS idx_write_audit_tenant_created
    ON data_access.write_audit (tenant_id, created_at DESC);

ALTER TABLE data_access.write_row_changes ENABLE ROW LEVEL SECURITY;
ALTER TABLE data_access.write_row_changes FORCE ROW LEVEL SECURITY;
ALTER TABLE data_access.write_audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE data_access.write_audit FORCE ROW LEVEL SECURITY;

CREATE POLICY capture_insert ON data_access.write_row_changes
    FOR INSERT TO retriva_data_write_capture
    WITH CHECK (tenant_id = current_setting('app.current_tenant', true)
                AND write_id = current_setting('app.data_write_item', true));
CREATE POLICY derive_read ON data_access.write_row_changes
    FOR SELECT TO retriva_agent_data_derive
    USING (tenant_id = current_setting('app.current_tenant', true)
           AND write_id = current_setting('app.data_write_item', true));
CREATE POLICY core_read ON data_access.write_row_changes
    FOR SELECT TO retriva_core
    USING (tenant_id = current_setting('app.current_tenant', true));

CREATE POLICY derive_audit ON data_access.write_audit
    FOR ALL TO retriva_agent_data_derive
    USING (tenant_id = current_setting('app.current_tenant', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant', true));
CREATE POLICY core_read ON data_access.write_audit
    FOR SELECT TO retriva_core
    USING (tenant_id = current_setting('app.current_tenant', true));

REVOKE ALL ON data_access.write_row_changes FROM PUBLIC;
REVOKE ALL ON data_access.write_audit FROM PUBLIC;
GRANT USAGE ON SCHEMA data_access TO retriva_data_write_capture,
    retriva_agent_data_derive;
GRANT INSERT ON data_access.write_row_changes TO retriva_data_write_capture;
GRANT SELECT ON data_access.write_row_changes TO retriva_agent_data_derive,
    retriva_core;
-- Append-only for every runtime role: no UPDATE or DELETE grant.
GRANT SELECT, INSERT ON data_access.write_audit TO retriva_agent_data_derive;
GRANT SELECT ON data_access.write_audit TO retriva_core;

-- ALTER … OWNER TO needs CREATE on the schema for the new owner; it is
-- granted only while the two functions are handed over, then revoked.
GRANT CREATE ON SCHEMA data_access TO retriva_data_write_capture;

CREATE OR REPLACE FUNCTION data_access.capture_row_change()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    w text := current_setting('app.data_write_item', true);
BEGIN
    IF w IS NULL OR w = '' THEN
        RETURN NULL;
    END IF;
    INSERT INTO data_access.write_row_changes
        (tenant_id, write_id, table_name, operation, row_before, row_after)
    VALUES (
        current_setting('app.current_tenant', true), w,
        TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME, TG_OP,
        CASE WHEN TG_OP IN ('UPDATE', 'DELETE') THEN to_jsonb(OLD) END,
        CASE WHEN TG_OP IN ('INSERT', 'UPDATE') THEN to_jsonb(NEW) END);
    RETURN NULL;
END
$$;
ALTER FUNCTION data_access.capture_row_change()
    OWNER TO retriva_data_write_capture;
REVOKE ALL ON FUNCTION data_access.capture_row_change() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION data_access.capture_row_change()
    TO retriva_migrator;

-- Configuration (TG_ARGV[0], JSON):
--   {"id": "<id column>", "prefix": "<id prefix>",
--    "tenant": "tenant_id",
--    "pending": ["<derived NOT NULL column>", ...],
--    "on_insert": {"<column>": "<value> | @actor | @item"},
--    "on_update": {"<column>": "<value> | @actor | @item"}}
CREATE OR REPLACE FUNCTION data_access.prepare_written_row()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    w      text := current_setting('app.data_write_item', true);
    actor  text := current_setting('app.data_write_actor', true);
    cfg    jsonb;
    patch  jsonb := '{}'::jsonb;
    stamps jsonb;
    k      text;
    v      text;
    idv    text;
BEGIN
    IF w IS NULL OR w = '' THEN
        RETURN NEW;
    END IF;
    cfg := TG_ARGV[0]::jsonb;
    IF TG_OP = 'INSERT' THEN
        idv := to_jsonb(NEW) ->> (cfg ->> 'id');
        IF idv IS NULL THEN
            idv := (cfg ->> 'prefix') || '_' || substr(md5(
                random()::text || clock_timestamp()::text || w), 1, 16);
            patch := patch || jsonb_build_object(cfg ->> 'id', idv);
        END IF;
        patch := patch || jsonb_build_object(
            coalesce(cfg ->> 'tenant', 'tenant_id'),
            current_setting('app.current_tenant', true));
        FOR k IN SELECT jsonb_array_elements_text(
                coalesce(cfg -> 'pending', '[]'::jsonb)) LOOP
            IF (to_jsonb(NEW) ->> k) IS NULL THEN
                patch := patch || jsonb_build_object(k, '~pending:' || idv);
            END IF;
        END LOOP;
        stamps := coalesce(cfg -> 'on_insert', '{}'::jsonb);
    ELSE
        stamps := coalesce(cfg -> 'on_update', '{}'::jsonb);
    END IF;
    FOR k, v IN SELECT * FROM jsonb_each_text(stamps) LOOP
        patch := patch || jsonb_build_object(k, CASE v
            WHEN '@actor' THEN actor WHEN '@item' THEN w ELSE v END);
    END LOOP;
    NEW := jsonb_populate_record(NEW, patch);
    RETURN NEW;
END
$$;
ALTER FUNCTION data_access.prepare_written_row()
    OWNER TO retriva_data_write_capture;
REVOKE ALL ON FUNCTION data_access.prepare_written_row() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION data_access.prepare_written_row()
    TO retriva_migrator;

REVOKE CREATE ON SCHEMA data_access FROM retriva_data_write_capture;
