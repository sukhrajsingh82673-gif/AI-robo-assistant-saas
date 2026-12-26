#!/bin/sh
# Step 10B Integration PostgreSQL Role Provisioning (zero hardcoded credentials).
set -eu

: "${POSTGRES_DB:?set POSTGRES_DB}"
: "${DB_APP_PASSWORD:?set DB_APP_PASSWORD}"
: "${DB_WORKER_PASSWORD:?set DB_WORKER_PASSWORD}"
DB_MIGRATOR_PASSWORD="${DB_MIGRATOR_PASSWORD:-${DB_APP_PASSWORD}}"
DB_BACKUP_PASSWORD="${DB_BACKUP_PASSWORD:-${DB_WORKER_PASSWORD}}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=db_name="$POSTGRES_DB" \
  --set=app_pw="$DB_APP_PASSWORD" \
  --set=worker_pw="$DB_WORKER_PASSWORD" \
  --set=migrator_pw="$DB_MIGRATOR_PASSWORD" \
  --set=backup_pw="$DB_BACKUP_PASSWORD" <<'EOSQL'
-- psql does not interpolate :'var' inside a dollar-quoted DO block. Use
-- format(...) + \gexec so passwords are safely quoted outside the block.
SELECT format('CREATE ROLE zonata_app WITH LOGIN PASSWORD %L', :'app_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'zonata_app')
\gexec
SELECT format('CREATE ROLE zonata_worker WITH LOGIN PASSWORD %L', :'worker_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'zonata_worker')
\gexec
SELECT format('CREATE ROLE zonata_migrator WITH LOGIN PASSWORD %L', :'migrator_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'zonata_migrator')
\gexec
SELECT format('CREATE ROLE zonata_backup WITH REPLICATION LOGIN PASSWORD %L', :'backup_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'zonata_backup')
\gexec

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM zonata_app;
REVOKE CREATE ON SCHEMA public FROM zonata_worker;
REVOKE CREATE ON SCHEMA public FROM zonata_backup;

GRANT CONNECT, CREATE ON DATABASE :"db_name" TO zonata_migrator;
GRANT USAGE, CREATE ON SCHEMA public TO zonata_migrator;
ALTER DEFAULT PRIVILEGES FOR ROLE zonata_migrator IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO zonata_app;
ALTER DEFAULT PRIVILEGES FOR ROLE zonata_migrator IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO zonata_app;
ALTER DEFAULT PRIVILEGES FOR ROLE zonata_migrator IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO zonata_worker;
ALTER DEFAULT PRIVILEGES FOR ROLE zonata_migrator IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO zonata_worker;
ALTER DEFAULT PRIVILEGES FOR ROLE zonata_migrator IN SCHEMA public GRANT SELECT ON TABLES TO zonata_backup;

GRANT CONNECT ON DATABASE :"db_name" TO zonata_app;
GRANT USAGE ON SCHEMA public TO zonata_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO zonata_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO zonata_app;

GRANT CONNECT ON DATABASE :"db_name" TO zonata_worker;
GRANT USAGE ON SCHEMA public TO zonata_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO zonata_worker;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO zonata_worker;

GRANT CONNECT ON DATABASE :"db_name" TO zonata_backup;
GRANT USAGE ON SCHEMA public TO zonata_backup;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO zonata_backup;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO zonata_backup;
EOSQL
