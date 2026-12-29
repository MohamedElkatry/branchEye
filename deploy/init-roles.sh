#!/bin/bash
set -euo pipefail
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres <<SQL
CREATE ROLE brancheye_owner LOGIN PASSWORD '${OWNER_DB_PASSWORD}';
CREATE ROLE brancheye_app LOGIN NOBYPASSRLS PASSWORD '${APP_DB_PASSWORD}';
CREATE ROLE brancheye_admin LOGIN BYPASSRLS PASSWORD '${ADMIN_DB_PASSWORD}';
CREATE DATABASE brancheye OWNER brancheye_owner;
SQL
