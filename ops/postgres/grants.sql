-- Grants for an existing ad_nms database (run once as a superuser).
-- Roles are created separately; see the "Running without Docker" section in README.md.
--
--   psql -h 127.0.0.1 -U postgres -d ad_nms -f ops/postgres/grants.sql
--
GRANT CONNECT ON DATABASE ad_nms TO ad_nms_migration, ad_nms_runtime;
GRANT USAGE, CREATE ON SCHEMA public TO ad_nms_migration;
GRANT USAGE ON SCHEMA public TO ad_nms_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE ad_nms_migration IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ad_nms_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE ad_nms_migration IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO ad_nms_runtime;
