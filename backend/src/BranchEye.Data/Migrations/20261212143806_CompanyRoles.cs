using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace BranchEye.Data.Migrations
{
    /// <summary>
    /// Roles belong to a company. Each company gets one protected Admin role (is_admin) and its own
    /// copies of the default roles, and every user has exactly one role (users.role_id), replacing
    /// user_roles. Also adds the owner contact to companies.
    ///
    /// Hand-written around EF's scaffold: the old text ids can't become uuids in place, and existing
    /// assignments are carried over. This runs as brancheye_owner, which row-level security filters
    /// (FORCE), so the backfill lifts FORCE on the tables it reads and puts each back as it was.
    /// </summary>
    public partial class CompanyRoles : Migration
    {
        // Written out here, not taken from Role.DefaultNames, so this migration stays the same
        // if the defaults change later.
        private const string DefaultRoles = """
            ('Company Admin', true), ('Executive', false), ('Finance', false),
            ('Operations', false), ('Inventory & Supply', false), ('Branch Manager', false)
            """;

        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.AddColumn<string>(name: "owner_name", schema: "app", table: "companies", type: "text", nullable: true);
            migrationBuilder.AddColumn<string>(name: "owner_email", schema: "app", table: "companies", type: "text", nullable: true);
            migrationBuilder.AddColumn<string>(name: "owner_phone", schema: "app", table: "companies", type: "text", nullable: true);

            // The product-wide roles stay readable as legacy_roles until the backfill is done.
            migrationBuilder.Sql("""
                ALTER TABLE app.user_roles DROP CONSTRAINT fk_user_roles_roles_role_id;
                ALTER TABLE app.roles RENAME TO legacy_roles;
                ALTER TABLE app.legacy_roles RENAME CONSTRAINT pk_roles TO pk_legacy_roles;
                """);

            migrationBuilder.CreateTable(
                name: "roles",
                schema: "app",
                columns: table => new
                {
                    id = table.Column<Guid>(type: "uuid", nullable: false, defaultValueSql: "uuidv7()"),
                    company_id = table.Column<Guid>(type: "uuid", nullable: false),
                    name = table.Column<string>(type: "text", nullable: false),
                    is_admin = table.Column<bool>(type: "boolean", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("pk_roles", x => x.id);
                    table.UniqueConstraint("ak_roles_company_id_id", x => new { x.company_id, x.id });
                    table.ForeignKey(
                        name: "fk_roles_companies_company_id",
                        column: x => x.company_id,
                        principalSchema: "app",
                        principalTable: "companies",
                        principalColumn: "id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateIndex(
                name: "ix_roles_company_id_admin",
                schema: "app",
                table: "roles",
                column: "company_id",
                unique: true,
                filter: "is_admin");

            migrationBuilder.CreateIndex(
                name: "ix_roles_company_id_name",
                schema: "app",
                table: "roles",
                columns: new[] { "company_id", "name" },
                unique: true);

            migrationBuilder.AddColumn<Guid>(name: "role_id", schema: "app", table: "users", type: "uuid", nullable: true);

            // Every company gets its roles. Each user gets one: Admin if they had Company Admin,
            // otherwise their old role (it has the same name), otherwise Branch Manager. The owner
            // contact starts as each company's earliest admin.
            migrationBuilder.Sql($$"""
                DO $$
                DECLARE
                    companies_forced boolean;
                    users_forced boolean;
                    user_roles_forced boolean;
                BEGIN
                    SELECT relforcerowsecurity INTO companies_forced FROM pg_class WHERE oid = 'app.companies'::regclass;
                    SELECT relforcerowsecurity INTO users_forced FROM pg_class WHERE oid = 'app.users'::regclass;
                    SELECT relforcerowsecurity INTO user_roles_forced FROM pg_class WHERE oid = 'app.user_roles'::regclass;
                    ALTER TABLE app.companies NO FORCE ROW LEVEL SECURITY;
                    ALTER TABLE app.users NO FORCE ROW LEVEL SECURITY;
                    ALTER TABLE app.user_roles NO FORCE ROW LEVEL SECURITY;

                    INSERT INTO app.roles (company_id, name, is_admin)
                    SELECT c.id, d.name, d.is_admin
                    FROM app.companies c
                    CROSS JOIN (VALUES {{DefaultRoles}}) AS d(name, is_admin);

                    UPDATE app.users u
                    SET role_id = r.id
                    FROM app.roles r
                    WHERE r.company_id = u.company_id
                      AND r.name = COALESCE(
                          (SELECT lr.name
                           FROM app.user_roles ur
                           JOIN app.legacy_roles lr ON lr.id = ur.role_id
                           WHERE ur.user_id = u.id
                           ORDER BY (ur.role_id = 'company_admin') DESC, lr.name
                           LIMIT 1),
                          'Branch Manager');

                    UPDATE app.companies c
                    SET owner_name = a.full_name, owner_email = a.email
                    FROM (SELECT DISTINCT ON (u.company_id) u.company_id, u.full_name, u.email
                          FROM app.users u
                          JOIN app.roles r ON r.id = u.role_id AND r.is_admin
                          ORDER BY u.company_id, u.created_at) a
                    WHERE a.company_id = c.id;

                    IF companies_forced THEN ALTER TABLE app.companies FORCE ROW LEVEL SECURITY; END IF;
                    IF users_forced THEN ALTER TABLE app.users FORCE ROW LEVEL SECURITY; END IF;
                    IF user_roles_forced THEN ALTER TABLE app.user_roles FORCE ROW LEVEL SECURITY; END IF;
                END
                $$;
                """);

            migrationBuilder.AlterColumn<Guid>(
                name: "role_id",
                schema: "app",
                table: "users",
                type: "uuid",
                nullable: false,
                oldClrType: typeof(Guid),
                oldType: "uuid",
                oldNullable: true);

            migrationBuilder.CreateIndex(
                name: "ix_users_company_id_role_id",
                schema: "app",
                table: "users",
                columns: new[] { "company_id", "role_id" });

            // Includes the company, so a user can't be given another company's role.
            migrationBuilder.AddForeignKey(
                name: "fk_users_roles_company_id_role_id",
                schema: "app",
                table: "users",
                columns: new[] { "company_id", "role_id" },
                principalSchema: "app",
                principalTable: "roles",
                principalColumns: new[] { "company_id", "id" },
                onDelete: ReferentialAction.Restrict);

            migrationBuilder.DropTable(name: "user_roles", schema: "app");
            migrationBuilder.DropTable(name: "legacy_roles", schema: "app");

            // Same isolation as every other company table (TenantSecurity). The new table has no
            // grants yet; brancheye_app gets writes for the Roles page, limited to its company.
            migrationBuilder.Sql("""
                ALTER TABLE app.roles ENABLE ROW LEVEL SECURITY;
                ALTER TABLE app.roles FORCE ROW LEVEL SECURITY;
                CREATE POLICY tenant_isolation ON app.roles
                    USING (company_id = app.current_company_id())
                    WITH CHECK (company_id = app.current_company_id());

                GRANT SELECT, INSERT, UPDATE, DELETE ON app.roles TO brancheye_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON app.roles TO brancheye_admin;
                """);
        }

        /// <summary>
        /// Back to product-wide roles and user_roles. Assignments carry back by role name, so users
        /// on a role the company created itself lose their assignment.
        /// </summary>
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropForeignKey(name: "fk_users_roles_company_id_role_id", schema: "app", table: "users");
            migrationBuilder.DropIndex(name: "ix_users_company_id_role_id", schema: "app", table: "users");

            migrationBuilder.Sql("""
                DROP POLICY tenant_isolation ON app.roles;
                ALTER TABLE app.roles RENAME TO company_roles;
                ALTER TABLE app.company_roles RENAME CONSTRAINT pk_roles TO pk_company_roles;
                """);

            migrationBuilder.CreateTable(
                name: "roles",
                schema: "app",
                columns: table => new
                {
                    id = table.Column<string>(type: "text", nullable: false),
                    name = table.Column<string>(type: "text", nullable: false)
                },
                constraints: table => table.PrimaryKey("pk_roles", x => x.id));

            migrationBuilder.InsertData(
                schema: "app",
                table: "roles",
                columns: new[] { "id", "name" },
                values: new object[,]
                {
                    { "branch_manager", "Branch Manager" },
                    { "company_admin", "Company Admin" },
                    { "executive", "Executive" },
                    { "finance", "Finance" },
                    { "inventory", "Inventory & Supply" },
                    { "operations", "Operations" }
                });

            migrationBuilder.CreateTable(
                name: "user_roles",
                schema: "app",
                columns: table => new
                {
                    user_id = table.Column<Guid>(type: "uuid", nullable: false),
                    role_id = table.Column<string>(type: "text", nullable: false),
                    company_id = table.Column<Guid>(type: "uuid", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("pk_user_roles", x => new { x.user_id, x.role_id });
                    table.ForeignKey(
                        name: "fk_user_roles_roles_role_id",
                        column: x => x.role_id,
                        principalSchema: "app",
                        principalTable: "roles",
                        principalColumn: "id",
                        onDelete: ReferentialAction.Restrict);
                    table.ForeignKey(
                        name: "fk_user_roles_users_company_id_user_id",
                        columns: x => new { x.company_id, x.user_id },
                        principalSchema: "app",
                        principalTable: "users",
                        principalColumns: new[] { "company_id", "id" },
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateIndex(name: "ix_user_roles_company_id_user_id", schema: "app", table: "user_roles", columns: new[] { "company_id", "user_id" });
            migrationBuilder.CreateIndex(name: "ix_user_roles_role_id", schema: "app", table: "user_roles", column: "role_id");

            migrationBuilder.Sql("""
                DO $$
                DECLARE
                    users_forced boolean;
                BEGIN
                    SELECT relforcerowsecurity INTO users_forced FROM pg_class WHERE oid = 'app.users'::regclass;
                    ALTER TABLE app.users NO FORCE ROW LEVEL SECURITY;
                    ALTER TABLE app.company_roles NO FORCE ROW LEVEL SECURITY;

                    INSERT INTO app.user_roles (company_id, user_id, role_id)
                    SELECT u.company_id, u.id, r.id
                    FROM app.users u
                    JOIN app.company_roles cr ON cr.id = u.role_id
                    JOIN app.roles r ON r.name = cr.name;

                    IF users_forced THEN ALTER TABLE app.users FORCE ROW LEVEL SECURITY; END IF;
                END
                $$;

                ALTER TABLE app.user_roles ENABLE ROW LEVEL SECURITY;
                ALTER TABLE app.user_roles FORCE ROW LEVEL SECURITY;
                CREATE POLICY tenant_isolation ON app.user_roles
                    USING (company_id = app.current_company_id())
                    WITH CHECK (company_id = app.current_company_id());

                GRANT SELECT ON app.roles TO brancheye_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON app.user_roles TO brancheye_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON app.roles, app.user_roles TO brancheye_admin;
                """);

            migrationBuilder.DropColumn(name: "role_id", schema: "app", table: "users");
            migrationBuilder.DropTable(name: "company_roles", schema: "app");

            migrationBuilder.DropColumn(name: "owner_name", schema: "app", table: "companies");
            migrationBuilder.DropColumn(name: "owner_email", schema: "app", table: "companies");
            migrationBuilder.DropColumn(name: "owner_phone", schema: "app", table: "companies");
        }
    }
}
