using System.Text.Json;
using BranchEye.Api.Access;
using BranchEye.Api.Auth;
using BranchEye.Core.Access;
using BranchEye.Core.Companies;
using BranchEye.Data;
using Microsoft.EntityFrameworkCore;

namespace BranchEye.Api.Settings;

/// <summary>Percentages of net sales. Null: no target.</summary>
public sealed record TargetSettings(decimal? FoodCostPercent, decimal? WastePercent, decimal? ExpensesPercent);

/// <summary>The limit that raises each alert. Null: that alert is off.</summary>
public sealed record AlertSettings(
    decimal? FoodCostPercent,
    decimal? WastePercent,
    decimal? ForecastGapPercent,
    decimal? StockCoverDays,
    decimal? ReconciliationVariance,
    int? SyncGapMinutes);

public sealed record SettingsDetails(TargetSettings Targets, AlertSettings Alerts);

/// <summary>Replaces every target and alert limit. A null or missing value clears that one.</summary>
public sealed record UpdateSettingsRequest(TargetSettings? Targets, AlertSettings? Alerts)
{
    /// <summary>The settings to save, rounded to the two decimals the database keeps, or what is wrong with them.</summary>
    public (SettingsDetails? Settings, string? Problem) Check()
    {
        if (Targets is null || Alerts is null)
            return (null, "Send both targets and alerts.");

        var targets = new TargetSettings(
            Round(Targets.FoodCostPercent), Round(Targets.WastePercent), Round(Targets.ExpensesPercent));
        var alerts = new AlertSettings(
            Round(Alerts.FoodCostPercent), Round(Alerts.WastePercent), Round(Alerts.ForecastGapPercent),
            Round(Alerts.StockCoverDays), Round(Alerts.ReconciliationVariance), Alerts.SyncGapMinutes);

        var problem =
            Limit("The food cost target", targets.FoodCostPercent, 100)
            ?? Limit("The waste target", targets.WastePercent, 100)
            ?? Limit("The expenses target", targets.ExpensesPercent, 100)
            ?? Limit("The food cost alert", alerts.FoodCostPercent, 100)
            ?? Limit("The waste alert", alerts.WastePercent, 100)
            ?? Limit("The forecast alert", alerts.ForecastGapPercent, 100)
            ?? Limit("The stock cover alert", alerts.StockCoverDays, 365)
            ?? Limit("The reconciliation alert", alerts.ReconciliationVariance, 1_000_000_000)
            ?? Limit("The sync alert", alerts.SyncGapMinutes, 7 * 24 * 60);
        return problem is null ? (new SettingsDetails(targets, alerts), null) : (null, problem);
    }

    private static decimal? Round(decimal? value) =>
        value is { } v ? decimal.Round(v, 2, MidpointRounding.AwayFromZero) : null;

    private static string? Limit(string what, decimal? value, int max) =>
        value is <= 0 || value > max ? FormattableString.Invariant($"{what} must be more than 0 and at most {max:N0}.") : null;
}

/// <summary>
/// The company's targets and alert limits. Changing them needs company.manage, which only the Admin
/// role has. Every signed-in user can read them, because the pages show results against the targets.
/// </summary>
public static class SettingsEndpoints
{
    public static RouteGroupBuilder MapSettingsEndpoints(this RouteGroupBuilder api)
    {
        var settings = api.MapGroup("/settings").WithTags("Settings");
        settings.MapGet("/", Get);
        settings.MapPut("/", Update).RequirePermission(Permissions.CompanyManage);
        return api;
    }

    private static async Task<IResult> Get(HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken)
    {
        var companyId = Actor(http).CompanyId;
        return TypedResults.Ok(Describe(await db.CompanySettings.SingleAsync(s => s.CompanyId == companyId, cancellationToken)));
    }

    private static async Task<IResult> Update(
        UpdateSettingsRequest request, HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken)
    {
        var (after, problem) = request.Check();
        if (after is null)
            return AuthEndpoints.Error(StatusCodes.Status400BadRequest, "invalid_request", problem!);

        var companyId = Actor(http).CompanyId;
        var settings = await db.CompanySettings.SingleAsync(s => s.CompanyId == companyId, cancellationToken);
        var before = Describe(settings);
        if (after != before)
        {
            settings.TargetFoodCostPercent = after.Targets.FoodCostPercent;
            settings.TargetWastePercent = after.Targets.WastePercent;
            settings.TargetExpensesPercent = after.Targets.ExpensesPercent;
            settings.AlertFoodCostPercent = after.Alerts.FoodCostPercent;
            settings.AlertWastePercent = after.Alerts.WastePercent;
            settings.AlertForecastGapPercent = after.Alerts.ForecastGapPercent;
            settings.AlertStockCoverDays = after.Alerts.StockCoverDays;
            settings.AlertReconciliationVariance = after.Alerts.ReconciliationVariance;
            settings.AlertSyncGapMinutes = after.Alerts.SyncGapMinutes;
            AddAudit(db, http, "settings_update", "company_settings", companyId.ToString(), new { before, after });
            await db.SaveChangesAsync(cancellationToken);
        }
        return TypedResults.Ok(after);
    }

    // The /api group has already turned away requests with no signed-in user.
    internal static AppUser Actor(HttpContext http) =>
        http.CurrentUser() ?? throw new InvalidOperationException("This endpoint needs a signed-in user.");

    internal static void AddAudit(
        BranchEyeDbContext db, HttpContext http, string action, string entityType, string entityId, object details)
    {
        var actor = Actor(http);
        db.AuditLog.Add(new AuditLogEntry
        {
            CompanyId = actor.CompanyId,
            UserId = actor.Id,
            Action = action,
            EntityType = entityType,
            EntityId = entityId,
            Details = JsonSerializer.Serialize(details, JsonSerializerOptions.Web),
            Ip = http.Connection.RemoteIpAddress,
        });
    }

    private static SettingsDetails Describe(CompanySettings s) => new(
        new TargetSettings(s.TargetFoodCostPercent, s.TargetWastePercent, s.TargetExpensesPercent),
        new AlertSettings(s.AlertFoodCostPercent, s.AlertWastePercent, s.AlertForecastGapPercent,
            s.AlertStockCoverDays, s.AlertReconciliationVariance, s.AlertSyncGapMinutes));
}
