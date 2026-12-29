using BranchEye.Core.Companies;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;

namespace BranchEye.Data.Configurations;

internal sealed class CompanySettingsConfiguration : IEntityTypeConfiguration<CompanySettings>
{
    public void Configure(EntityTypeBuilder<CompanySettings> b)
    {
        b.ToTable("company_settings", t =>
        {
            // A null passes these checks: no target, or an alert that is off.
            t.HasCheckConstraint("ck_company_settings_percents", """
                target_food_cost_percent > 0 AND target_food_cost_percent <= 100
                AND target_waste_percent > 0 AND target_waste_percent <= 100
                AND target_expenses_percent > 0 AND target_expenses_percent <= 100
                AND alert_food_cost_percent > 0 AND alert_food_cost_percent <= 100
                AND alert_waste_percent > 0 AND alert_waste_percent <= 100
                AND alert_forecast_gap_percent > 0 AND alert_forecast_gap_percent <= 100
                """);
            t.HasCheckConstraint("ck_company_settings_limits",
                "alert_stock_cover_days > 0 AND alert_reconciliation_variance > 0 AND alert_sync_gap_minutes > 0");
        });
        b.HasKey(s => s.CompanyId);
        b.Property(s => s.TargetFoodCostPercent).HasPrecision(5, 2);
        b.Property(s => s.TargetWastePercent).HasPrecision(5, 2);
        b.Property(s => s.TargetExpensesPercent).HasPrecision(5, 2);
        b.Property(s => s.AlertFoodCostPercent).HasPrecision(5, 2);
        b.Property(s => s.AlertWastePercent).HasPrecision(5, 2);
        b.Property(s => s.AlertForecastGapPercent).HasPrecision(5, 2);
        b.Property(s => s.AlertStockCoverDays).HasPrecision(5, 2);
        b.Property(s => s.AlertReconciliationVariance).HasPrecision(12, 2);
        b.HasOne<Company>().WithOne().HasForeignKey<CompanySettings>(s => s.CompanyId).OnDelete(DeleteBehavior.Restrict);
    }
}

/// <summary>
/// The parts every company list shares. The unique index on (company_id, lower(name)) is in the
/// migration that creates each table, because EF Core can't describe an index on an expression.
/// </summary>
internal abstract class CompanyListItemConfiguration<T>(string table) : IEntityTypeConfiguration<T>
    where T : CompanyListItem
{
    public void Configure(EntityTypeBuilder<T> b)
    {
        b.ToTable(table);
        b.HasKey(x => x.Id);
        b.Property(x => x.Id).UseIdentityAlwaysColumn();
        // Lets other tables reference (company_id, id), so a row can never point at another company's entry.
        b.HasAlternateKey(x => new { x.CompanyId, x.Id });
        b.HasOne<Company>().WithMany().HasForeignKey(x => x.CompanyId).OnDelete(DeleteBehavior.Restrict);
    }
}

internal sealed class CostCenterConfiguration() : CompanyListItemConfiguration<CostCenter>("cost_centers");

internal sealed class WasteReasonConfiguration() : CompanyListItemConfiguration<WasteReason>("waste_reasons");

internal sealed class SalesChannelConfiguration() : CompanyListItemConfiguration<SalesChannel>("sales_channels");

internal sealed class PaymentMethodConfiguration() : CompanyListItemConfiguration<PaymentMethod>("payment_methods");

internal sealed class ProductCategoryConfiguration() : CompanyListItemConfiguration<ProductCategory>("product_categories");
