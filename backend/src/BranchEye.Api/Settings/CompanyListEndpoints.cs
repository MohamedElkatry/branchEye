using BranchEye.Api.Access;
using BranchEye.Api.Auth;
using BranchEye.Core.Access;
using BranchEye.Core.Companies;
using BranchEye.Data;
using Microsoft.EntityFrameworkCore;
using Npgsql;

namespace BranchEye.Api.Settings;

public sealed record ListItemDetails(int Id, string Name, bool IsActive);

public sealed record CreateListItemRequest(string? Name);

/// <summary>Replaces both fields. IsActive false stops offering the entry for new records.</summary>
public sealed record UpdateListItemRequest(string? Name, bool? IsActive);

/// <summary>
/// The lists a company keeps for itself: cost centers, waste reasons, sales channels, payment methods
/// and product categories. Changing them needs company.manage, which only the Admin role has. Every
/// signed-in user can read them, to choose from them and to filter by them.
/// </summary>
public static class CompanyListEndpoints
{
    private const int MaxNameLength = 100;

    public static RouteGroupBuilder MapCompanyListEndpoints(this RouteGroupBuilder api)
    {
        MapList(api, "/cost-centers", "cost_center", name => new CostCenter { Name = name });
        MapList(api, "/waste-reasons", "waste_reason", name => new WasteReason { Name = name });
        MapList(api, "/sales-channels", "sales_channel", name => new SalesChannel { Name = name });
        MapList(api, "/payment-methods", "payment_method", name => new PaymentMethod { Name = name });
        MapList(api, "/product-categories", "product_category", name => new ProductCategory { Name = name });
        return api;
    }

    /// <param name="entity">What an entry is called in the audit log and in error codes.</param>
    private static void MapList<T>(RouteGroupBuilder api, string path, string entity, Func<string, T> create)
        where T : CompanyListItem
    {
        var list = api.MapGroup(path).WithTags("Settings");

        list.MapGet("/", (HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken) =>
        {
            var companyId = SettingsEndpoints.Actor(http).CompanyId;
            return db.Set<T>()
                .Where(x => x.CompanyId == companyId)
                .OrderBy(x => x.Name)
                .Select(x => new ListItemDetails(x.Id, x.Name, x.IsActive))
                .ToListAsync(cancellationToken);
        });

        list.MapPost("/", async (CreateListItemRequest request, HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken) =>
        {
            if (CleanName(request.Name) is not { } name)
                return InvalidName();

            // The entry and its audit row together: the audit row needs the entry's id.
            await using var transaction = await db.Database.BeginTransactionAsync(cancellationToken);
            var item = create(name);
            item.CompanyId = SettingsEndpoints.Actor(http).CompanyId;
            db.Add(item);
            if (!await TrySaveAsync(db, cancellationToken))
                return NameTaken();
            var details = Describe(item);
            SettingsEndpoints.AddAudit(db, http, $"{entity}_create", entity, item.Id.ToString(), details);
            await db.SaveChangesAsync(cancellationToken);
            await transaction.CommitAsync(cancellationToken);
            return TypedResults.Json(details, statusCode: StatusCodes.Status201Created);
        }).RequirePermission(Permissions.CompanyManage);

        list.MapPut("/{id:int}", async (int id, UpdateListItemRequest request, HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken) =>
        {
            if (CleanName(request.Name) is not { } name)
                return InvalidName();
            if (request.IsActive is not { } isActive)
                return AuthEndpoints.Error(StatusCodes.Status400BadRequest, "invalid_request", "Say whether it is active.");

            var companyId = SettingsEndpoints.Actor(http).CompanyId;
            var item = await db.Set<T>().SingleOrDefaultAsync(x => x.CompanyId == companyId && x.Id == id, cancellationToken);
            if (item is null)
                return AuthEndpoints.Error(StatusCodes.Status404NotFound, $"{entity}_not_found", "This entry doesn't exist.");

            var before = Describe(item);
            item.Name = name;
            item.IsActive = isActive;
            var after = Describe(item);
            if (after != before)
            {
                SettingsEndpoints.AddAudit(db, http, $"{entity}_update", entity, item.Id.ToString(), new { before, after });
                if (!await TrySaveAsync(db, cancellationToken))
                    return NameTaken();
            }
            return TypedResults.Ok(after);
        }).RequirePermission(Permissions.CompanyManage);
    }

    /// <summary>False when a unique index refused the change, such as a name the company already uses.</summary>
    internal static async Task<bool> TrySaveAsync(BranchEyeDbContext db, CancellationToken cancellationToken)
    {
        try
        {
            await db.SaveChangesAsync(cancellationToken);
            return true;
        }
        catch (DbUpdateException e) when (e.InnerException is PostgresException { SqlState: PostgresErrorCodes.UniqueViolation })
        {
            return false;
        }
    }

    /// <summary>The trimmed name, or null when it can't be used.</summary>
    internal static string? CleanName(string? name)
    {
        name = name?.Trim();
        return string.IsNullOrEmpty(name) || name.Length > MaxNameLength || name.Any(char.IsControl) ? null : name;
    }

    private static ListItemDetails Describe(CompanyListItem item) => new(item.Id, item.Name, item.IsActive);

    internal static IResult InvalidName() =>
        AuthEndpoints.Error(StatusCodes.Status400BadRequest, "invalid_request", $"Enter a name of up to {MaxNameLength} characters.");

    private static IResult NameTaken() =>
        AuthEndpoints.Error(StatusCodes.Status409Conflict, "name_taken", "The list already has this name. It may be turned off.");
}
