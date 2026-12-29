using BranchEye.Api.Access;
using BranchEye.Api.Auth;
using BranchEye.Api.Settings;
using BranchEye.Core.Access;
using BranchEye.Core.Companies;
using BranchEye.Data;
using Microsoft.EntityFrameworkCore;

namespace BranchEye.Api.Branches;

public sealed record BranchDetails(
    int Id,
    string Code,
    string Name,
    string? City,
    string? Street,
    string? Phone,
    TimeOnly? OpensAt,
    TimeOnly? ClosesAt,
    TimeOnly BusinessDayCutoff,
    DateOnly? OpenedOn,
    DateOnly? ComparableFrom,
    bool IsActive);

/// <summary>
/// Adds a branch, or replaces all of its fields. An empty optional field clears it, and an empty
/// cutoff means 05:00. IsActive is for updates only: a new branch is always active.
/// </summary>
public sealed record SaveBranchRequest(
    string? Code,
    string? Name,
    string? City,
    string? Street,
    string? Phone,
    TimeOnly? OpensAt,
    TimeOnly? ClosesAt,
    TimeOnly? BusinessDayCutoff,
    DateOnly? OpenedOn,
    DateOnly? ComparableFrom,
    bool? IsActive)
{
    private const int MaxCodeLength = 20;
    private const int MaxTextLength = 200;
    private const int MaxPhoneLength = 30;

    public SaveBranchRequest Cleaned() => this with
    {
        Code = Clean(Code)?.ToUpperInvariant(),
        Name = CompanyListEndpoints.CleanName(Name),
        City = Clean(City),
        Street = Clean(Street),
        Phone = Clean(Phone),
        BusinessDayCutoff = BusinessDayCutoff ?? Branch.DefaultBusinessDayCutoff,
    };

    /// <summary>What is wrong with a cleaned request, or null when it can be saved.</summary>
    public string? Problem()
    {
        if (Code is null || Code.Length > MaxCodeLength || !Code.All(c => char.IsAsciiLetterOrDigit(c) || c is '-' or '_'))
            return $"Enter a branch code of up to {MaxCodeLength} letters, digits, - or _.";
        if (Name is null)
            return "Enter a branch name of up to 100 characters.";
        if (!Fits(City, MaxTextLength) || !Fits(Street, MaxTextLength))
            return $"The city and street can have up to {MaxTextLength} characters each.";
        if (!Fits(Phone, MaxPhoneLength))
            return $"The phone number can have up to {MaxPhoneLength} characters.";
        if (OpensAt.HasValue != ClosesAt.HasValue)
            return "Enter both the opening and the closing time, or neither.";
        if (OpensAt is { } opens && ClosesAt is { } closes)
        {
            if (opens == closes)
                return "The opening and closing times can't be the same. For a branch open 24 hours, leave both empty.";
            // The cutoff has to fall while the branch is closed, or one shift's sales would be split over two days.
            if (BusinessDayCutoff > opens || (closes < opens && BusinessDayCutoff < closes))
                return "The business day has to start while the branch is closed: after closing time and no later than opening time.";
        }
        if (OpenedOn is { } opened && ComparableFrom < opened)
            return "Like-for-like comparisons can't start before the branch opened.";
        return null;
    }

    public void ApplyTo(Branch branch)
    {
        branch.Code = Code!;
        branch.Name = Name!;
        branch.City = City;
        branch.Street = Street;
        branch.Phone = Phone;
        branch.OpensAt = OpensAt;
        branch.ClosesAt = ClosesAt;
        branch.BusinessDayCutoff = BusinessDayCutoff!.Value;
        branch.OpenedOn = OpenedOn;
        branch.ComparableFrom = ComparableFrom;
    }

    private static bool Fits(string? value, int max) => value is null || (value.Length <= max && !value.Any(char.IsControl));

    private static string? Clean(string? value) => string.IsNullOrWhiteSpace(value) ? null : value.Trim();
}

/// <summary>
/// The company's branches. A user reads the ones they can see; changing them needs company.manage,
/// which only the Admin role has.
/// </summary>
public static class BranchEndpoints
{
    public static RouteGroupBuilder MapBranchEndpoints(this RouteGroupBuilder api)
    {
        var branches = api.MapGroup("/branches").WithTags("Branches");
        branches.MapGet("/", List);
        branches.MapPost("/", Create).RequirePermission(Permissions.CompanyManage);
        branches.MapPut("/{id:int}", Update).RequirePermission(Permissions.CompanyManage);
        return api;
    }

    private static async Task<IResult> List(
        HttpContext http, BranchEyeDbContext db, AccessService accessService, CancellationToken cancellationToken)
    {
        var actor = SettingsEndpoints.Actor(http);
        var access = await accessService.GetAsync(actor, cancellationToken);
        var branches = await db.Branches.AsNoTracking()
            .Where(b => b.CompanyId == actor.CompanyId)
            .VisibleTo(access)
            .OrderBy(b => b.Name).ThenBy(b => b.Id)
            .ToListAsync(cancellationToken);
        return TypedResults.Ok(branches.Select(Describe));
    }

    private static async Task<IResult> Create(
        SaveBranchRequest request, HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken)
    {
        request = request.Cleaned();
        if (request.Problem() is { } problem)
            return Invalid(problem);

        // The branch and its audit row together: the audit row needs the branch's id.
        await using var transaction = await db.Database.BeginTransactionAsync(cancellationToken);
        var branch = new Branch { CompanyId = SettingsEndpoints.Actor(http).CompanyId, Code = request.Code!, Name = request.Name! };
        request.ApplyTo(branch);
        db.Branches.Add(branch);
        if (!await CompanyListEndpoints.TrySaveAsync(db, cancellationToken))
            return CodeTaken();
        var details = Describe(branch);
        SettingsEndpoints.AddAudit(db, http, "branch_create", "branch", branch.Id.ToString(), details);
        await db.SaveChangesAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        return TypedResults.Json(details, statusCode: StatusCodes.Status201Created);
    }

    private static async Task<IResult> Update(
        int id, SaveBranchRequest request, HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken)
    {
        request = request.Cleaned();
        if (request.Problem() is { } problem)
            return Invalid(problem);
        if (request.IsActive is not { } isActive)
            return Invalid("Say whether it is active.");

        var companyId = SettingsEndpoints.Actor(http).CompanyId;
        var branch = await db.Branches.SingleOrDefaultAsync(b => b.CompanyId == companyId && b.Id == id, cancellationToken);
        if (branch is null)
            return AuthEndpoints.Error(StatusCodes.Status404NotFound, "branch_not_found", "This branch doesn't exist.");

        var before = Describe(branch);
        request.ApplyTo(branch);
        branch.IsActive = isActive;
        var after = Describe(branch);
        if (after != before)
        {
            SettingsEndpoints.AddAudit(db, http, "branch_update", "branch", branch.Id.ToString(), new { before, after });
            if (!await CompanyListEndpoints.TrySaveAsync(db, cancellationToken))
                return CodeTaken();
        }
        return TypedResults.Ok(after);
    }

    private static BranchDetails Describe(Branch b) => new(
        b.Id, b.Code, b.Name, b.City, b.Street, b.Phone, b.OpensAt, b.ClosesAt, b.BusinessDayCutoff,
        b.OpenedOn, b.ComparableFrom, b.IsActive);

    private static IResult Invalid(string message) =>
        AuthEndpoints.Error(StatusCodes.Status400BadRequest, "invalid_request", message);

    private static IResult CodeTaken() =>
        AuthEndpoints.Error(StatusCodes.Status409Conflict, "code_taken", "Another branch already has this code. It may be turned off.");
}
