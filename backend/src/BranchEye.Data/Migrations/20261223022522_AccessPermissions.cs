using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

#pragma warning disable CA1814 // Prefer jagged arrays over multidimensional

namespace BranchEye.Data.Migrations
{
    /// <summary>
    /// Permissions: a product-wide catalog (permissions, seeded from Permissions.All) and the
    /// permissions each company gives its roles (role_permissions, isolated per company). Also
    /// protects the Admin role in the database: it can't be changed or deleted, and neither it nor
    /// an admin-only permission can appear in role_permissions.
    /// </summary>
    public partial class AccessPermissions : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.CreateTable(
                name: "permissions",
                schema: "app",
                columns: table => new
                {
                    key = table.Column<string>(type: "text", nullable: false),
                    module = table.Column<string>(type: "text", nullable: false),
                    admin_only = table.Column<bool>(type: "boolean", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("pk_permissions", x => x.key);
                });

            migrationBuilder.CreateTable(
                name: "role_permissions",
                schema: "app",
                columns: table => new
                {
                    role_id = table.Column<Guid>(type: "uuid", nullable: false),
                    permission_key = table.Column<string>(type: "text", nullable: false),
                    company_id = table.Column<Guid>(type: "uuid", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("pk_role_permissions", x => new { x.role_id, x.permission_key });
                    table.ForeignKey(
                        name: "fk_role_permissions_permissions_permission_key",
                        column: x => x.permission_key,
                        principalSchema: "app",
                        principalTable: "permissions",
                        principalColumn: "key",
                        onDelete: ReferentialAction.Cascade);
                    table.ForeignKey(
                        name: "fk_role_permissions_roles_company_id_role_id",
                        columns: x => new { x.company_id, x.role_id },
                        principalSchema: "app",
                        principalTable: "roles",
                        principalColumns: new[] { "company_id", "id" },
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.InsertData(
                schema: "app",
                table: "permissions",
                columns: new[] { "key", "admin_only", "module" },
                values: new object[,]
                {
                    { "company.manage", true, "company" },
                    { "roles.manage", true, "roles" },
                    { "users.manage", true, "users" }
                });

            migrationBuilder.CreateIndex(
                name: "ix_role_permissions_company_id_role_id",
                schema: "app",
                table: "role_permissions",
                columns: new[] { "company_id", "role_id" });

            migrationBuilder.CreateIndex(
                name: "ix_role_permissions_permission_key",
                schema: "app",
                table: "role_permissions",
                column: "permission_key");

            // Same isolation as every other company table (TenantSecurity). The catalog has no
            // company, so like the old product-wide roles it has no row-level security.
            migrationBuilder.Sql("""
                ALTER TABLE app.role_permissions ENABLE ROW LEVEL SECURITY;
                ALTER TABLE app.role_permissions FORCE ROW LEVEL SECURITY;
                CREATE POLICY tenant_isolation ON app.role_permissions
                    USING (company_id = app.current_company_id())
                    WITH CHECK (company_id = app.current_company_id());

                GRANT SELECT ON app.permissions TO brancheye_app, brancheye_admin;
                GRANT SELECT, INSERT, UPDATE, DELETE ON app.role_permissions TO brancheye_app, brancheye_admin;
                """);

            // The Admin role has every permission through the check, so it takes no rows, and
            // admin-only permissions can't be given to any other role. Enforced here as well as in
            // the code that saves roles, so no caller can get around it.
            migrationBuilder.Sql("""
                CREATE FUNCTION app.check_role_permission() RETURNS trigger
                LANGUAGE plpgsql
                AS $$
                BEGIN
                    IF EXISTS (SELECT 1 FROM app.roles r WHERE r.id = NEW.role_id AND r.is_admin) THEN
                        RAISE EXCEPTION 'The Admin role has every permission and takes no role_permissions rows.'
                            USING ERRCODE = 'check_violation';
                    END IF;
                    IF EXISTS (SELECT 1 FROM app.permissions p WHERE p.key = NEW.permission_key AND p.admin_only) THEN
                        RAISE EXCEPTION 'Permission % is for the Admin role only.', NEW.permission_key
                            USING ERRCODE = 'check_violation';
                    END IF;
                    RETURN NEW;
                END
                $$;

                CREATE TRIGGER check_role_permission
                    BEFORE INSERT OR UPDATE ON app.role_permissions
                    FOR EACH ROW EXECUTE FUNCTION app.check_role_permission();
                """);

            // The Admin role can't be edited or deleted, and no other role can be turned into it.
            // (The unique index on roles already stops a second Admin role per company.)
            migrationBuilder.Sql("""
                CREATE FUNCTION app.protect_admin_role() RETURNS trigger
                LANGUAGE plpgsql
                AS $$
                BEGIN
                    IF TG_OP = 'DELETE' THEN
                        IF OLD.is_admin THEN
                            RAISE EXCEPTION 'The Admin role can''t be deleted.' USING ERRCODE = 'check_violation';
                        END IF;
                        RETURN OLD;
                    END IF;
                    IF OLD.is_admin OR NEW.is_admin THEN
                        RAISE EXCEPTION 'The Admin role can''t be changed, and no role can become it.'
                            USING ERRCODE = 'check_violation';
                    END IF;
                    RETURN NEW;
                END
                $$;

                CREATE TRIGGER protect_admin_role
                    BEFORE UPDATE OR DELETE ON app.roles
                    FOR EACH ROW EXECUTE FUNCTION app.protect_admin_role();
                """);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.Sql("""
                DROP TRIGGER protect_admin_role ON app.roles;
                DROP FUNCTION app.protect_admin_role();
                DROP TRIGGER check_role_permission ON app.role_permissions;
                DROP FUNCTION app.check_role_permission();
                """);

            migrationBuilder.DropTable(
                name: "role_permissions",
                schema: "app");

            migrationBuilder.DropTable(
                name: "permissions",
                schema: "app");
        }
    }
}
