namespace BranchEye.Core.Access;

/// <summary>One product-wide list of roles; it has no company.</summary>
public sealed class Role
{
    public const string CompanyAdmin = "company_admin";
    public const string Executive = "executive";
    public const string Finance = "finance";
    public const string Operations = "operations";
    public const string Inventory = "inventory";
    public const string BranchManager = "branch_manager";

    public required string Id { get; set; }
    public required string Name { get; set; }
}

public sealed class UserRole
{
    public Guid CompanyId { get; set; }
    public Guid UserId { get; set; }
    public required string RoleId { get; set; }
}

/// <summary>A branch the user may see. Ignored when <see cref="AppUser.AllBranches"/> is set.</summary>
public sealed class UserBranchScope
{
    public Guid CompanyId { get; set; }
    public Guid UserId { get; set; }
    public int BranchId { get; set; }
}
