namespace BranchEye.Core.Companies;

/// <summary>
/// A company's targets and alert limits: one row per company, created with it. Monthly sales targets
/// per branch are not here; they are budgets (M5).
/// </summary>
public sealed class CompanySettings
{
    public Guid CompanyId { get; set; }

    // Targets the pages compare results with, as a percentage of net sales. Null: no target set yet.
    public decimal? TargetFoodCostPercent { get; set; }
    public decimal? TargetWastePercent { get; set; }
    public decimal? TargetExpensesPercent { get; set; }

    // Crossing one of these raises an alert (the alert engine comes in M6). Null: that alert is off.
    /// <summary>Food cost above this percentage of net sales.</summary>
    public decimal? AlertFoodCostPercent { get; set; } = 31;
    /// <summary>Waste above this percentage of net sales.</summary>
    public decimal? AlertWastePercent { get; set; } = 5;
    /// <summary>Net sales further than this percentage from the forecast, above or below.</summary>
    public decimal? AlertForecastGapPercent { get; set; } = 10;
    /// <summary>Stock that covers fewer days of use than this.</summary>
    public decimal? AlertStockCoverDays { get; set; } = 2;
    /// <summary>A day's POS and ERP totals further apart than this amount, in the company's currency.</summary>
    public decimal? AlertReconciliationVariance { get; set; } = 500;
    /// <summary>Minutes without sales arriving from the POS.</summary>
    public int? AlertSyncGapMinutes { get; set; } = 60;
}
