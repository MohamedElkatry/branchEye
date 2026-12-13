using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace BranchEye.Data.Migrations
{
    /// <summary>
    /// Sign-in. Before anyone has signed in the API doesn't know the company, so row-level security
    /// hides every user. app.find_login_company is the one narrow way across companies: given a
    /// normalized email it returns that user's company id and nothing else. The API then sets that
    /// company and reads the user under row-level security as usual.
    /// </summary>
    public partial class LoginLookup : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            // SECURITY DEFINER runs the function as its owner, brancheye_owner. FORCE ROW LEVEL
            // SECURITY would filter even the owner, so it is lifted for app.users only. That changes
            // nothing for brancheye_app, the API's account: it still sees only its own company's users.
            // CREATE OR REPLACE: a database that ran this migration under its earlier id
            // (20261210190703) already has the function, and applying it again must not fail.
            migrationBuilder.Sql("""
                ALTER TABLE app.users NO FORCE ROW LEVEL SECURITY;

                CREATE OR REPLACE FUNCTION app.find_login_company(p_normalized_email text) RETURNS uuid
                LANGUAGE sql STABLE SECURITY DEFINER
                SET search_path = pg_catalog, pg_temp
                AS $$ SELECT u.company_id FROM app.users u WHERE u.normalized_email = p_normalized_email $$;

                REVOKE ALL ON FUNCTION app.find_login_company(text) FROM PUBLIC;
                GRANT EXECUTE ON FUNCTION app.find_login_company(text) TO brancheye_app, brancheye_admin;
                """);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.Sql("""
                DROP FUNCTION app.find_login_company(text);
                ALTER TABLE app.users FORCE ROW LEVEL SECURITY;
                """);
        }
    }
}
