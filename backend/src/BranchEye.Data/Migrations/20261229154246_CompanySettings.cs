using System;
using Microsoft.EntityFrameworkCore.Migrations;
using Npgsql.EntityFrameworkCore.PostgreSQL.Metadata;

#nullable disable

namespace BranchEye.Data.Migrations
{
    /// <summary>
    /// Each company's targets and alert limits (company_settings), and the lists it keeps for itself
    /// (cost_centers, waste_reasons). Companies that already exist get the same starting values as new ones.
    /// </summary>
    public partial class CompanySettings : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.CreateTable(
                name: "company_settings",
                schema: "app",
                columns: table => new
                {
                    company_id = table.Column<Guid>(type: "uuid", nullable: false),
                    target_food_cost_percent = table.Column<decimal>(type: "numeric(5,2)", precision: 5, scale: 2, nullable: true),
                    target_waste_percent = table.Column<decimal>(type: "numeric(5,2)", precision: 5, scale: 2, nullable: true),
                    target_expenses_percent = table.Column<decimal>(type: "numeric(5,2)", precision: 5, scale: 2, nullable: true),
                    alert_food_cost_percent = table.Column<decimal>(type: "numeric(5,2)", precision: 5, scale: 2, nullable: true),
                    alert_waste_percent = table.Column<decimal>(type: "numeric(5,2)", precision: 5, scale: 2, nullable: true),
                    alert_forecast_gap_percent = table.Column<decimal>(type: "numeric(5,2)", precision: 5, scale: 2, nullable: true),
                    alert_stock_cover_days = table.Column<decimal>(type: "numeric(5,2)", precision: 5, scale: 2, nullable: true),
                    alert_reconciliation_variance = table.Column<decimal>(type: "numeric(12,2)", precision: 12, scale: 2, nullable: true),
                    alert_sync_gap_minutes = table.Column<int>(type: "integer", nullable: true)
                },
                constraints: table =>
                {
                    table.PrimaryKey("pk_company_settings", x => x.company_id);
                    table.CheckConstraint("ck_company_settings_limits", "alert_stock_cover_days > 0 AND alert_reconciliation_variance > 0 AND alert_sync_gap_minutes > 0");
                    table.CheckConstraint("ck_company_settings_percents", "target_food_cost_percent > 0 AND target_food_cost_percent <= 100\nAND target_waste_percent > 0 AND target_waste_percent <= 100\nAND target_expenses_percent > 0 AND target_expenses_percent <= 100\nAND alert_food_cost_percent > 0 AND alert_food_cost_percent <= 100\nAND alert_waste_percent > 0 AND alert_waste_percent <= 100\nAND alert_forecast_gap_percent > 0 AND alert_forecast_gap_percent <= 100");
                    table.ForeignKey(
                        name: "fk_company_settings_companies_company_id",
                        column: x => x.company_id,
                        principalSchema: "app",
                        principalTable: "companies",
                        principalColumn: "id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateTable(
                name: "cost_centers",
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
                    table.PrimaryKey("pk_cost_centers", x => x.id);
                    table.UniqueConstraint("ak_cost_centers_company_id_id", x => new { x.company_id, x.id });
                    table.ForeignKey(
                        name: "fk_cost_centers_companies_company_id",
                        column: x => x.company_id,
                        principalSchema: "app",
                        principalTable: "companies",
                        principalColumn: "id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateTable(
                name: "waste_reasons",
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
                    table.PrimaryKey("pk_waste_reasons", x => x.id);
                    table.UniqueConstraint("ak_waste_reasons_company_id_id", x => new { x.company_id, x.id });
                    table.ForeignKey(
                        name: "fk_waste_reasons_companies_company_id",
                        column: x => x.company_id,
                        principalSchema: "app",
                        principalTable: "companies",
                        principalColumn: "id",
                        onDelete: ReferentialAction.Restrict);
                });

            // One entry per name in a company's list, ignoring case.
            migrationBuilder.Sql("""
                CREATE UNIQUE INDEX ix_cost_centers_company_id_name ON app.cost_centers (company_id, lower(name));
                CREATE UNIQUE INDEX ix_waste_reasons_company_id_name ON app.waste_reasons (company_id, lower(name));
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

                    INSERT INTO app.company_settings (company_id, alert_food_cost_percent, alert_waste_percent,
                        alert_forecast_gap_percent, alert_stock_cover_days, alert_reconciliation_variance, alert_sync_gap_minutes)
                    SELECT id, 31, 5, 10, 2, 500, 60 FROM app.companies;

                    INSERT INTO app.cost_centers (company_id, name, is_active)
                    SELECT c.id, d.name, true
                    FROM app.companies c
                    CROSS JOIN (VALUES ('Raw Materials'), ('Salaries'), ('Rent'), ('Utilities'), ('Marketing'), ('Maintenance')) AS d(name);

                    INSERT INTO app.waste_reasons (company_id, name, is_active)
                    SELECT c.id, d.name, true
                    FROM app.companies c
                    CROSS JOIN (VALUES ('Overproduction'), ('Expiration'), ('Spoilage'), ('Customer Return'), ('Other')) AS d(name);

                    IF companies_forced THEN ALTER TABLE app.companies FORCE ROW LEVEL SECURITY; END IF;
                END
                $$;
                """);

            // Same isolation as every other company table (TenantSecurity).
            foreach (var table in new[] { "company_settings", "cost_centers", "waste_reasons" })
            {
                migrationBuilder.Sql($"""
                    ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY;
                    ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY;
                    CREATE POLICY tenant_isolation ON app.{table}
                        USING (company_id = app.current_company_id())
                        WITH CHECK (company_id = app.current_company_id());
                    """);
            }

            // The customer API can't delete any of these, and settings rows are created with the company.
            migrationBuilder.Sql("""
                GRANT SELECT, UPDATE ON app.company_settings TO brancheye_app;
                GRANT SELECT, INSERT, UPDATE ON app.cost_centers, app.waste_reasons TO brancheye_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON app.company_settings, app.cost_centers, app.waste_reasons TO brancheye_admin;
                """);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropTable(
                name: "company_settings",
                schema: "app");

            migrationBuilder.DropTable(
                name: "cost_centers",
                schema: "app");

            migrationBuilder.DropTable(
                name: "waste_reasons",
                schema: "app");
        }
    }
}
