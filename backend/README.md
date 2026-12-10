# BranchEye backend

ASP.NET Core on .NET 10 (LTS) with PostgreSQL 18. This is Phase 1: the solution, the first tables, and company isolation enforced by PostgreSQL row-level security.

**Database changes: read [MIGRATIONS.md](MIGRATIONS.md).**

## Layout

```
src/BranchEye.Api     HTTP host: /health, Swagger (Development)
src/BranchEye.Core    domain: companies, branches, users, roles, ITenantContext
src/BranchEye.Data    EF Core DbContext, migrations, tenancy interceptor
db/roles.sql          the three database roles
db/setup-local.sh     creates the roles and the local `brancheye` database
```

## Run locally

You need the .NET 10 SDK and PostgreSQL 18 (Postgres.app is fine) on `localhost:5432`.

```bash
./db/setup-local.sh                                   # once: roles + database
dotnet tool restore
dotnet ef database update --project src/BranchEye.Data
dotnet run --project src/BranchEye.Api                # http://localhost:5080
```

- `GET /health` returns `Healthy` when the API can reach Postgres as `brancheye_app`.
- Swagger is at `/swagger`.
- The React dev server (`npm run dev` in `frontend/`) sends `/api` and `/auth` to the API.

**Postgres.app:** the first time a new program connects, Postgres.app may ask you to allow it. Until you answer, the connection waits and times out after 15 seconds. If `/health` hangs, check for that dialog.

## How company isolation works

| Role | Used by | Row-level security |
|---|---|---|
| `brancheye_owner` | migrations | applies (FORCE) |
| `brancheye_app` | customer API | applies |
| `brancheye_admin` | admin console (later) | bypassed; audited |

1. Every customer table has `company_id`, and a `tenant_isolation` policy compares it with `app.current_company_id()`. That function reads the `app.company_id` connection setting.
2. `TenantConnectionInterceptor` sets that value each time EF Core opens a connection, using the scoped `ITenantContext`. When no company is set it clears the value, so every tenant table returns nothing.
3. The company will come from the signed-in session, never from the URL or the request body. Each login belongs to exactly one company.
4. Composite foreign keys such as `(company_id, branch_id)` stop a row from pointing at another company's branch or user, even for the admin role.

The local passwords in `db/roles.sql` and `appsettings.Development.json` are for development and CI only.
