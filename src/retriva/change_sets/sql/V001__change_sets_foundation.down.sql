-- Spec 052: remove the change-set store.
DROP TABLE IF EXISTS change_sets.items CASCADE;
DROP TABLE IF EXISTS change_sets.sets CASCADE;
DROP SCHEMA IF EXISTS change_sets CASCADE;
