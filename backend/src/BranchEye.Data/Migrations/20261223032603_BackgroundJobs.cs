using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace BranchEye.Data.Migrations
{
    /// <summary>
    /// Background jobs. Hangfire creates and upgrades its own tables, as brancheye_app, inside the
    /// hangfire schema; that schema is the only place brancheye_app may create anything.
    /// app.open_company_ids tells the scheduler which companies to run for: like
    /// app.find_login_company, it crosses companies but returns only ids.
    /// </summary>
    public partial class BackgroundJobs : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.Sql("""
                CREATE SCHEMA hangfire;
                GRANT USAGE, CREATE ON SCHEMA hangfire TO brancheye_app;
                """);

            // SECURITY DEFINER runs as brancheye_owner, which FORCE would still filter (see LoginLookup).
            // brancheye_app stays filtered: it sees only the current company's row.
            migrationBuilder.Sql("""
                ALTER TABLE app.companies NO FORCE ROW LEVEL SECURITY;

                CREATE FUNCTION app.open_company_ids() RETURNS SETOF uuid
                LANGUAGE sql STABLE SECURITY DEFINER
                SET search_path = pg_catalog, pg_temp
                AS $$ SELECT c.id FROM app.companies c WHERE c.closed_at IS NULL $$;

                REVOKE ALL ON FUNCTION app.open_company_ids() FROM PUBLIC;
                GRANT EXECUTE ON FUNCTION app.open_company_ids() TO brancheye_app;
                """);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.Sql("""
                DROP FUNCTION app.open_company_ids();
                ALTER TABLE app.companies FORCE ROW LEVEL SECURITY;
                DROP SCHEMA hangfire CASCADE;
                """);
        }
    }
}
