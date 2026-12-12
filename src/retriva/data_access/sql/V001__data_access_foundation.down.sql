-- SPDX-License-Identifier: Apache-2.0
-- Spec 053: remove the query audit.
DROP TABLE IF EXISTS data_access.query_audit CASCADE;
DROP SCHEMA IF EXISTS data_access CASCADE;
