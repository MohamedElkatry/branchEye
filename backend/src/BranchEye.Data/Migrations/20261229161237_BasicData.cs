using System;
using Microsoft.EntityFrameworkCore.Migrations;
using Npgsql.EntityFrameworkCore.PostgreSQL.Metadata;

#nullable disable

namespace BranchEye.Data.Migrations
{
    /// <summary>
    /// Products and their categories, sales channels and payment methods. Companies that already exist
    /// get the same starting channels and payment methods as new ones.
    /// </summary>
    public partial class BasicData : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.CreateTable(
                name: "payment_methods",
                schema: "app",
                columns: table => new
                {
                    id = table.Column<int>(type: "integer", nullable: false)
                        .Annotation("Npgsql:ValueGenerationStrategy", NpgsqlValueGenerationStrategy.IdentityAlwaysColumn),
                    company_id = table.Column<Guid>(type: "uuid", nullable: false),
                    name = table.Column<string>(type: "text", nullable: false),
                    is_active = table.Column<bool>(type: "boolean", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("pk_payment_methods", x => x.id);
                    table.UniqueConstraint("ak_payment_methods_company_id_id", x => new { x.company_id, x.id });
                    table.ForeignKey(
                        name: "fk_payment_methods_companies_company_id",
                        column: x => x.company_id,
                        principalSchema: "app",
                        principalTable: "companies",
                        principalColumn: "id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateTable(
                name: "product_categories",
                schema: "app",
                columns: table => new
                {
                    id = table.Column<int>(type: "integer", nullable: false)
                        .Annotation("Npgsql:ValueGenerationStrategy", NpgsqlValueGenerationStrategy.IdentityAlwaysColumn),
                    company_id = table.Column<Guid>(type: "uuid", nullable: false),
                    name = table.Column<string>(type: "text", nullable: false),
                    is_active = table.Column<bool>(type: "boolean", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("pk_product_categories", x => x.id);
                    table.UniqueConstraint("ak_product_categories_company_id_id", x => new { x.company_id, x.id });
                    table.ForeignKey(
                        name: "fk_product_categories_companies_company_id",
                        column: x => x.company_id,
                        principalSchema: "app",
                        principalTable: "companies",
                        principalColumn: "id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateTable(
                name: "sales_channels",
                schema: "app",
                columns: table => new
                {
                    id = table.Column<int>(type: "integer", nullable: false)
                        .Annotation("Npgsql:ValueGenerationStrategy", NpgsqlValueGenerationStrategy.IdentityAlwaysColumn),
                    company_id = table.Column<Guid>(type: "uuid", nullable: false),
                    name = table.Column<string>(type: "text", nullable: false),
                    is_active = table.Column<bool>(type: "boolean", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("pk_sales_channels", x => x.id);
                    table.UniqueConstraint("ak_sales_channels_company_id_id", x => new { x.company_id, x.id });
                    table.ForeignKey(
                        name: "fk_sales_channels_companies_company_id",
                        column: x => x.company_id,
                        principalSchema: "app",
                        principalTable: "companies",
                        principalColumn: "id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateTable(
                name: "products",
                schema: "app",
                columns: table => new
                {
                    id = table.Column<int>(type: "integer", nullable: false)
                        .Annotation("Npgsql:ValueGenerationStrategy", NpgsqlValueGenerationStrategy.IdentityAlwaysColumn),
                    company_id = table.Column<Guid>(type: "uuid", nullable: false),
                    name = table.Column<string>(type: "text", nullable: false),
                    category_id = table.Column<int>(type: "integer", nullable: false),
                    price = table.Column<decimal>(type: "numeric(14,2)", precision: 14, scale: 2, nullable: false),
                    is_active = table.Column<bool>(type: "boolean", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("pk_products", x => x.id);
                    table.UniqueConstraint("ak_products_company_id_id", x => new { x.company_id, x.id });
                    table.CheckConstraint("ck_products_price", "price >= 0");
                    table.ForeignKey(
                        name: "fk_products_companies_company_id",
                        column: x => x.company_id,
                        principalSchema: "app",
                        principalTable: "companies",
                        principalColumn: "id",
                        onDelete: ReferentialAction.Restrict);
                    table.ForeignKey(
                        name: "fk_products_product_categories_company_id_category_id",
                        columns: x => new { x.company_id, x.category_id },
                        principalSchema: "app",
                        principalTable: "product_categories",
                        principalColumns: new[] { "company_id", "id" },
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateIndex(
                name: "ix_products_company_id_category_id",
                schema: "app",
                table: "products",
                columns: new[] { "company_id", "category_id" });

            // One entry per name in a company's list, ignoring case.
            migrationBuilder.Sql("""
                CREATE UNIQUE INDEX ix_sales_channels_company_id_name ON app.sales_channels (company_id, lower(name));
                CREATE UNIQUE INDEX ix_payment_methods_company_id_name ON app.payment_methods (company_id, lower(name));
                CREATE UNIQUE INDEX ix_product_categories_company_id_name ON app.product_categories (company_id, lower(name));
                CREATE UNIQUE INDEX ix_products_company_id_name ON app.products (company_id, lower(name));
                """);

            // Starting values for the companies that already exist. Runs before the new tables get
            // row-level security, and lifts it from companies meanwhile, because it applies to
            // brancheye_owner too and would hide every company.
            migrationBuilder.Sql("""
                DO $$
                DECLARE
                    companies_forced boolean;
                BEGIN
                    SELECT relforcerowsecurity INTO companies_forced FROM pg_class WHERE oid = 'app.companies'::regclass;
                    ALTER TABLE app.companies NO FORCE ROW LEVEL SECURITY;

                    INSERT INTO app.sales_channels (company_id, name, is_active)
                    SELECT c.id, d.name, true
                    FROM app.companies c
                    CROSS JOIN (VALUES ('Dine-in'), ('Takeaway'), ('Delivery'), ('Delivery Apps')) AS d(name);

                    INSERT INTO app.payment_methods (company_id, name, is_active)
                    SELECT c.id, d.name, true
                    FROM app.companies c
                    CROSS JOIN (VALUES ('Mada'), ('Visa / Mastercard'), ('Cash'), ('Apple Pay'), ('STC Pay')) AS d(name);

                    IF companies_forced THEN ALTER TABLE app.companies FORCE ROW LEVEL SECURITY; END IF;
                END
                $$;
                """);

            // Same isolation as every other company table (TenantSecurity).
            foreach (var table in new[] { "sales_channels", "payment_methods", "product_categories", "products" })
            {
                migrationBuilder.Sql($"""
                    ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY;
                    ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY;
                    CREATE POLICY tenant_isolation ON app.{table}
                        USING (company_id = app.current_company_id())
                        WITH CHECK (company_id = app.current_company_id());
                    """);
            }

            // The customer API can't delete any of these: past sales refer to them.
            migrationBuilder.Sql("""
                GRANT SELECT, INSERT, UPDATE ON app.sales_channels, app.payment_methods, app.product_categories, app.products TO brancheye_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON app.sales_channels, app.payment_methods, app.product_categories, app.products TO brancheye_admin;
                """);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropTable(
                name: "payment_methods",
                schema: "app");

            migrationBuilder.DropTable(
                name: "products",
                schema: "app");

            migrationBuilder.DropTable(
                name: "sales_channels",
                schema: "app");

            migrationBuilder.DropTable(
                name: "product_categories",
                schema: "app");
        }
    }
}
