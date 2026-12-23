namespace BranchEye.Core.Access;

/// <summary>
/// One thing a user can be allowed to do, such as viewing sales. The catalog is the same for every
/// company and comes from <see cref="Permissions"/>; the web app translates each key for display.
/// </summary>
public sealed class Permission
{
    public required string Key { get; set; }
    /// <summary>The area it belongs to (sales, inventory, users…), to group permissions on the Roles page.</summary>
    public required string Module { get; set; }
    /// <summary>Only the Admin role has it: it can't be added to any other role.</summary>
    public bool AdminOnly { get; set; }
}

/// <summary>A permission given to one of a company's roles. The Admin role has none: it has them all.</summary>
public sealed class RolePermission
{
    public Guid CompanyId { get; set; }
    public Guid RoleId { get; set; }
    public required string PermissionKey { get; set; }
}

/// <summary>
/// Every permission in the product. Endpoints name these constants, and the permissions table is
/// seeded from <see cref="All"/>, so adding one here needs a migration. The full catalog comes in M7.
/// </summary>
public static class Permissions
{
    public const string UsersManage = "users.manage";
    public const string RolesManage = "roles.manage";
    public const string CompanyManage = "company.manage";

    public static readonly IReadOnlyList<Permission> All =
    [
        new() { Key = UsersManage, Module = "users", AdminOnly = true },
        new() { Key = RolesManage, Module = "roles", AdminOnly = true },
        new() { Key = CompanyManage, Module = "company", AdminOnly = true },
    ];

    public static bool Exists(string key) => All.Any(p => p.Key == key);
}

/// <summary>
/// What one signed-in user may do and see. Admins have every permission and every branch; anyone
/// else has their role's permissions, and either every branch or the branches in user_branch_scope.
/// </summary>
public sealed class UserAccess
{
    public required bool IsAdmin { get; init; }
    public required IReadOnlySet<string> PermissionKeys { get; init; }
    public required bool AllBranches { get; init; }
    /// <summary>The branches the user may see. Empty, and not used, when <see cref="SeesAllBranches"/>.</summary>
    public required int[] BranchIds { get; init; }

    public bool SeesAllBranches => IsAdmin || AllBranches;

    public bool Has(string permissionKey) => IsAdmin || PermissionKeys.Contains(permissionKey);

    public bool CanSeeBranch(int branchId) => SeesAllBranches || BranchIds.Contains(branchId);
}

/// <summary>A row that belongs to one branch, so <see cref="BranchFilter"/> can limit it to the user's branches.</summary>
public interface IBranchScoped
{
    int BranchId { get; }
}

/// <summary>The branch filter: every query for branch data goes through one of these.</summary>
public static class BranchFilter
{
    public static IQueryable<Companies.Branch> VisibleTo(this IQueryable<Companies.Branch> branches, UserAccess access) =>
        access.SeesAllBranches ? branches : branches.Where(b => access.BranchIds.Contains(b.Id));

    public static IQueryable<T> InBranchesOf<T>(this IQueryable<T> rows, UserAccess access) where T : class, IBranchScoped =>
        access.SeesAllBranches ? rows : rows.Where(r => access.BranchIds.Contains(r.BranchId));
}
