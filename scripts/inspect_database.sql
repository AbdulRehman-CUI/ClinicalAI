-- READ ONLY. Execute only after separately authorizing the exact target.
\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL statement_timeout = '10s';
SELECT current_database(), current_user, current_schema(),
       current_setting('search_path') AS search_path,
       current_setting('server_version') AS server_version;
SELECT ssl, version AS tls_version FROM pg_stat_ssl WHERE pid = pg_backend_pid();
SELECT table_schema, table_name FROM information_schema.tables
WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
ORDER BY table_schema, table_name;
SELECT table_schema, table_name, column_name, data_type, is_nullable,
       character_maximum_length
FROM information_schema.columns
WHERE table_schema = current_schema()
ORDER BY table_name, ordinal_position;
SELECT schemaname, tablename, indexname, indexdef FROM pg_indexes
WHERE schemaname = current_schema() ORDER BY tablename, indexname;
SELECT conrelid::regclass AS table_name, conname, pg_get_constraintdef(oid)
FROM pg_constraint WHERE connamespace = current_schema()::regnamespace
ORDER BY conrelid::regclass::text, conname;
SELECT to_regclass('alembic_version') IS NOT NULL AS has_revision \gset
\if :has_revision
SELECT version_num FROM alembic_version;
\else
\echo 'No visible alembic_version table; do not assume an empty database.'
\endif
ROLLBACK;
