using System.Net.Mail;
using System.Text.Json;
using BranchEye.Api.Access;
using BranchEye.Api.Auth;
using BranchEye.Core.Access;
using BranchEye.Core.Companies;
using BranchEye.Data;
using Microsoft.EntityFrameworkCore;

namespace BranchEye.Api.Companies;

/// <summary>
/// The company's profile. Country, currency and time zone are read-only: changing them would change
/// what the company's past figures mean.
/// </summary>
public sealed record CompanyProfile(
    string Name,
    string? VatNumber,
    string? OwnerName,
    string? OwnerEmail,
    string? OwnerPhone,
    short FiscalYearStartMonth,
    string Country,
    string Currency,
    string TimeZone);

/// <summary>Replaces all of these fields. An empty VAT number or phone clears it.</summary>
public sealed record UpdateCompanyRequest(
    string? Name,
    string? VatNumber,
    string? OwnerName,
    string? OwnerEmail,
    string? OwnerPhone,
    short FiscalYearStartMonth)
{
    public UpdateCompanyRequest Trimmed() =>
        new(Clean(Name), Clean(VatNumber), Clean(OwnerName), Clean(OwnerEmail), Clean(OwnerPhone), FiscalYearStartMonth);

    /// <summary>What is wrong with a trimmed request, or null when it can be saved.</summary>
    public string? Problem(string country)
    {
        // The name goes into email subjects, so it has to be a single line.
        if (Name is null || Name.Length > 200 || Name.Any(char.IsControl))
            return "Enter a company name of up to 200 characters.";
        if (OwnerName is null)
            return "Enter the owner's name.";
        if (OwnerEmail is null || !MailAddress.TryCreate(OwnerEmail, out var address) || address.Address != OwnerEmail)
            return "Enter a valid email for the owner.";
        if (FiscalYearStartMonth is < 1 or > 12)
            return "Choose the month the fiscal year starts, from 1 to 12.";
        if (country == "SA" && VatNumber is not null && !IsSaudiVatNumber(VatNumber))
            return "A Saudi VAT number has 15 digits, and starts and ends with 3.";
        return null;
    }

    private static bool IsSaudiVatNumber(string value) =>
        value.Length == 15 && value.All(char.IsAsciiDigit) && value[0] == '3' && value[^1] == '3';

    private static string? Clean(string? value) => string.IsNullOrWhiteSpace(value) ? null : value.Trim();
}

/// <summary>The company settings API. It needs company.manage, which only the Admin role has.</summary>
public static class CompanyEndpoints
{
    public static RouteGroupBuilder MapCompanyEndpoints(this RouteGroupBuilder api)
    {
        var company = api.MapGroup("/company").WithTags("Company").RequirePermission(Permissions.CompanyManage);
        company.MapGet("/", Get);
        company.MapPut("/", Update);
        return api;
    }

    private static async Task<IResult> Get(HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken)
    {
        var companyId = Actor(http).CompanyId;
        return TypedResults.Ok(Describe(await db.Companies.SingleAsync(c => c.Id == companyId, cancellationToken)));
    }

    private static async Task<IResult> Update(
        UpdateCompanyRequest request, HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken)
    {
        var actor = Actor(http);
        var company = await db.Companies.SingleAsync(c => c.Id == actor.CompanyId, cancellationToken);
        request = request.Trimmed();
        if (request.Problem(company.Country) is { } problem)
            return AuthEndpoints.Error(StatusCodes.Status400BadRequest, "invalid_request", problem);

        var before = Describe(company);
        company.Name = request.Name!;
        company.VatNumber = request.VatNumber;
        company.OwnerName = request.OwnerName;
        company.OwnerEmail = request.OwnerEmail;
        company.OwnerPhone = request.OwnerPhone;
        company.FiscalYearStartMonth = request.FiscalYearStartMonth;

        var after = Describe(company);
        if (after != before)
        {
            db.AuditLog.Add(new AuditLogEntry
            {
                CompanyId = company.Id,
                UserId = actor.Id,
                Action = "company_update",
                EntityType = "company",
                EntityId = company.Id.ToString(),
                Details = JsonSerializer.Serialize(new { before, after }, JsonSerializerOptions.Web),
                Ip = http.Connection.RemoteIpAddress,
            });
            await db.SaveChangesAsync(cancellationToken);
        }
        return TypedResults.Ok(after);
    }

    // The permission check has already turned away requests with no signed-in user.
    private static AppUser Actor(HttpContext http) =>
        http.CurrentUser() ?? throw new InvalidOperationException("This endpoint needs a signed-in user.");

    private static CompanyProfile Describe(Company c) =>
        new(c.Name, c.VatNumber, c.OwnerName, c.OwnerEmail, c.OwnerPhone, c.FiscalYearStartMonth, c.Country, c.Currency, c.TimeZone);
}
