-- SPDX-License-Identifier: Apache-2.0
-- Spec 056: removes the generic-write capture, audit and trigger
-- functions.  CASCADE also drops the module triggers that call them
-- (a module's own down migration normally removes them first).
DROP FUNCTION IF EXISTS data_access.prepare_written_row() CASCADE;
DROP FUNCTION IF EXISTS data_access.capture_row_change() CASCADE;
DROP TABLE IF EXISTS data_access.write_audit;
DROP TABLE IF EXISTS data_access.write_row_changes;
