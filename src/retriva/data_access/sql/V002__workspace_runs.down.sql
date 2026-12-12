-- SPDX-License-Identifier: Apache-2.0
--
-- Spec 053 core.data_access V002 downgrade: drops the workspace run
-- records (an audit trail: export it first if it must be kept).

DROP TABLE IF EXISTS data_access.workspace_runs;
