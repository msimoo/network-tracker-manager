#!/bin/sh
set -eu

psql --set=ON_ERROR_STOP=1 \
  --set=migration_password="$ADNMS_MIGRATION_PASSWORD" \
  --set=runtime_password="$ADNMS_RUNTIME_PASSWORD" \
  --set=database_name="$POSTGRES_DB" \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" <<'SQL'
CREATE ROLE ad_nms_migration LOGIN PASSWORD :'migration_password';
CREATE ROLE ad_nms_runtime LOGIN PASSWORD :'runtime_password';
GRANT CONNECT ON DATABASE :"database_name" TO ad_nms_migration, ad_nms_runtime;
GRANT USAGE, CREATE ON SCHEMA public TO ad_nms_migration;
GRANT USAGE ON SCHEMA public TO ad_nms_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE ad_nms_migration IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ad_nms_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE ad_nms_migration IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO ad_nms_runtime;
SQL

