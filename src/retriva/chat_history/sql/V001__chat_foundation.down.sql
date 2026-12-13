-- SPDX-License-Identifier: Apache-2.0
-- Spec 042 (ADR-046): core.chat V001 downgrade.
--
-- DESTRUCTIVE: drops the chat schema and every stored conversation.
-- The framework requires --confirm-destructive; in addition this
-- script refuses while any conversation exists (§7, §25): stored
-- conversations leave only through the governed purge path.

DO $$
DECLARE
    _has_rows BOOLEAN := FALSE;
BEGIN
    PERFORM set_config('app.chat_privileged_purge', 'granted', true);
    IF to_regclass('chat.conversations') IS NOT NULL THEN
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM chat.conversations LIMIT 1)'
            INTO _has_rows;
    END IF;
    IF _has_rows THEN
        RAISE EXCEPTION 'CHAT_DOWNGRADE_REFUSED: chat.conversations is not '
            'empty; purge the conversations through the governed path first'
            USING ERRCODE = 'P0001';
    END IF;
END
$$;

DROP SCHEMA IF EXISTS chat CASCADE;
