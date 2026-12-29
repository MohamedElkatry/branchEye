using BranchEye.Api.Access;
using BranchEye.Api.Auth;
using BranchEye.Api.Settings;
using BranchEye.Core.Access;
using BranchEye.Core.Companies;
using BranchEye.Data;
using Microsoft.EntityFrameworkCore;

namespace BranchEye.Api.Products;

/// <param name="Price">Before VAT, in the company's currency.</param>
public sealed record ProductDetails(int Id, string Name, int CategoryId, decimal Price, bool IsActive);

/// <summary>
/// Adds a product, or replaces all of its fields. IsActive is for updates only: a new product is
/// always active.
/// </summary>
public sealed record SaveProductRequest(string? Name, int? CategoryId, decimal? Price, bool? IsActive);

/// <summary>
/// The company's products. Every signed-in user can read them; changing them needs company.manage,
/// which only the Admin role has. Their categories are a company list (CompanyListEndpoints).
/// </summary>
public static class ProductEndpoints
{
    private const decimal MaxPrice = 1_000_000;

    public static RouteGroupBuilder MapProductEndpoints(this RouteGroupBuilder api)
    {
        var products = api.MapGroup("/products").WithTags("Products");
        products.MapGet("/", List);
        products.MapPost("/", Create).RequirePermission(Permissions.CompanyManage);
        products.MapPut("/{id:int}", Update).RequirePermission(Permissions.CompanyManage);
        return api;
    }

    private static async Task<IResult> List(HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken)
    {
        var companyId = SettingsEndpoints.Actor(http).CompanyId;
        return TypedResults.Ok(await db.Products
            .Where(p => p.CompanyId == companyId)
            .OrderBy(p => p.Name)
            .Select(p => new ProductDetails(p.Id, p.Name, p.CategoryId, p.Price, p.IsActive))
            .ToListAsync(cancellationToken));
    }

    private static async Task<IResult> Create(
        SaveProductRequest request, HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken)
    {
        if (CompanyListEndpoints.CleanName(request.Name) is not { } name)
            return CompanyListEndpoints.InvalidName();
        if (CleanPrice(request.Price) is not { } price)
            return InvalidPrice();
        var companyId = SettingsEndpoints.Actor(http).CompanyId;
        if (request.CategoryId is not { } categoryId || !await IsActiveCategoryAsync(db, companyId, categoryId, cancellationToken))
            return InvalidCategory();

        // The product and its audit row together: the audit row needs the product's id.
        await using var transaction = await db.Database.BeginTransactionAsync(cancellationToken);
        var product = new Product { CompanyId = companyId, Name = name, CategoryId = categoryId, Price = price };
        db.Products.Add(product);
        if (!await CompanyListEndpoints.TrySaveAsync(db, cancellationToken))
            return NameTaken();
        var details = Describe(product);
        SettingsEndpoints.AddAudit(db, http, "product_create", "product", product.Id.ToString(), details);
        await db.SaveChangesAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        return TypedResults.Json(details, statusCode: StatusCodes.Status201Created);
    }

    private static async Task<IResult> Update(
        int id, SaveProductRequest request, HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken)
    {
        if (CompanyListEndpoints.CleanName(request.Name) is not { } name)
            return CompanyListEndpoints.InvalidName();
        if (CleanPrice(request.Price) is not { } price)
            return InvalidPrice();
        if (request.IsActive is not { } isActive)
            return Invalid("Say whether it is active.");

        var companyId = SettingsEndpoints.Actor(http).CompanyId;
        var product = await db.Products.SingleOrDefaultAsync(p => p.CompanyId == companyId && p.Id == id, cancellationToken);
        if (product is null)
            return AuthEndpoints.Error(StatusCodes.Status404NotFound, "product_not_found", "This product doesn't exist.");
        // A product may stay in a category that was turned off, but not move to one.
        if (request.CategoryId is not { } categoryId
            || (categoryId != product.CategoryId && !await IsActiveCategoryAsync(db, companyId, categoryId, cancellationToken)))
            return InvalidCategory();

        var before = Describe(product);
        product.Name = name;
        product.CategoryId = categoryId;
        product.Price = price;
        product.IsActive = isActive;
        var after = Describe(product);
        if (after != before)
        {
            SettingsEndpoints.AddAudit(db, http, "product_update", "product", product.Id.ToString(), new { before, after });
            if (!await CompanyListEndpoints.TrySaveAsync(db, cancellationToken))
                return NameTaken();
        }
        return TypedResults.Ok(after);
    }

    private static Task<bool> IsActiveCategoryAsync(
        BranchEyeDbContext db, Guid companyId, int categoryId, CancellationToken cancellationToken) =>
        db.ProductCategories.AnyAsync(c => c.CompanyId == companyId && c.Id == categoryId && c.IsActive, cancellationToken);

    /// <summary>The price rounded to the two decimals the database keeps, or null when it can't be used.</summary>
    private static decimal? CleanPrice(decimal? price) =>
        price is >= 0 and <= MaxPrice ? decimal.Round(price.Value, 2, MidpointRounding.AwayFromZero) : null;

    private static ProductDetails Describe(Product p) => new(p.Id, p.Name, p.CategoryId, p.Price, p.IsActive);

    private static IResult Invalid(string message) =>
        AuthEndpoints.Error(StatusCodes.Status400BadRequest, "invalid_request", message);

    private static IResult InvalidPrice() =>
        Invalid(FormattableString.Invariant($"Enter a price from 0 to {MaxPrice:N0}."));

    private static IResult InvalidCategory() => Invalid("Choose one of the company's active categories.");

    private static IResult NameTaken() =>
        AuthEndpoints.Error(StatusCodes.Status409Conflict, "name_taken", "Another product already has this name. It may be turned off.");
}
