#!/usr/bin/env bash
# Creates the BranchEye roles and the local `brancheye` database on your PostgreSQL 18 server.
# Run once; safe to run again. Connects as your superuser (by default, your Mac user).
set -euo pipefail

cd "$(dirname "$0")"
PSQL="${PSQL:-$(command -v psql || echo /Applications/Postgres.app/Contents/Versions/latest/bin/psql)}"
DB_NAME="${BRANCHEYE_DB:-brancheye}"

"$PSQL" -v ON_ERROR_STOP=1 -d postgres -f roles.sql

if "$PSQL" -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname = '$DB_NAME'" | grep -q 1; then
  echo "Database $DB_NAME already exists."
else
  "$PSQL" -v ON_ERROR_STOP=1 -d postgres -c "CREATE DATABASE \"$DB_NAME\" OWNER brancheye_owner"
  echo "Created database $DB_NAME."
fi

echo "Now apply migrations:  dotnet tool restore && dotnet ef database update --project src/BranchEye.Data"
