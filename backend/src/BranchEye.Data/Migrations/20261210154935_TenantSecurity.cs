using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace BranchEye.Data.Migrations
{
    /// <summary>
    /// Company isolation in the database itself: row-level security on every table that
    /// carries company_id, plus each database role's privileges. Needs the roles from
    /// db/roles.sql to exist first.
    /// </summary>
    public partial class TenantSecurity : Migration
    {
        // Every app table whose rows belong to one company. New tenant tables must be added
        // here (or in a later migration).
        private static readonly string[] TenantTables =
        [
            "branches", "users", "user_roles", "user_tokens", "user_branch_scope", "audit_log",
        ];

        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            // NULLIF: once a session has set the value, PostgreSQL returns '' rather than NULL
            // after a reset, and ''::uuid would fail instead of matching nothing.
            migrationBuilder.Sql("""
                CREATE FUNCTION app.current_company_id() RETURNS uuid
                LANGUAGE sql STABLE PARALLEL SAFE
                AS $$ SELECT NULLIF(current_setting('app.company_id', true), '')::uuid $$;
                """);

            migrationBuilder.Sql("""
                ALTER TABLE app.companies ENABLE ROW LEVEL SECURITY;
                ALTER TABLE app.companies FORCE ROW LEVEL SECURITY;
                CREATE POLICY tenant_isolation ON app.companies
                    USING (id = app.current_company_id())
                    WITH CHECK (id = app.current_company_id());
                """);

            foreach (var table in TenantTables)
            {
                migrationBuilder.Sql($"""
                    ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY;
                    ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY;
                    CREATE POLICY tenant_isolation ON app.{table}
                        USING (company_id = app.current_company_id())
                        WITH CHECK (company_id = app.current_company_id());
                    """);
            }

            // brancheye_app: the customer API. Can't create or
            // delete companies, can't hard-delete branches, and can only append to the audit log.
            migrationBuilder.Sql("""
                GRANT USAGE ON SCHEMA app TO brancheye_app;
                GRANT SELECT, UPDATE ON app.companies TO brancheye_app;
                GRANT SELECT, INSERT, UPDATE ON app.branches TO brancheye_app;
                GRANT SELECT ON app.roles TO brancheye_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON app.users, app.user_roles, app.user_tokens, app.user_branch_scope TO brancheye_app;
                GRANT SELECT, INSERT ON app.audit_log TO brancheye_app;
                GRANT USAGE ON ALL SEQUENCES IN SCHEMA app TO brancheye_app;
                """);

            // brancheye_admin: the admin console. BYPASSRLS lets it work across companies;
            // the audit log stays append-only for it too.
            migrationBuilder.Sql("""
                GRANT USAGE ON SCHEMA app TO brancheye_admin;
                GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO brancheye_admin;
                REVOKE UPDATE, DELETE, TRUNCATE ON app.audit_log FROM brancheye_admin;
                GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO brancheye_admin;
                """);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.Sql("""
                REVOKE ALL ON ALL TABLES IN SCHEMA app FROM brancheye_app, brancheye_admin;
                REVOKE ALL ON ALL SEQUENCES IN SCHEMA app FROM brancheye_app, brancheye_admin;
                REVOKE ALL ON SCHEMA app FROM brancheye_app, brancheye_admin;
                """);

            foreach (var table in TenantTables.Append("companies"))
            {
                migrationBuilder.Sql($"""
                    DROP POLICY tenant_isolation ON app.{table};
                    ALTER TABLE app.{table} NO FORCE ROW LEVEL SECURITY;
                    ALTER TABLE app.{table} DISABLE ROW LEVEL SECURITY;
                    """);
            }

            migrationBuilder.Sql("DROP FUNCTION app.current_company_id();");
        }
    }
}
