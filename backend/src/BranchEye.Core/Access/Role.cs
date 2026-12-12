namespace BranchEye.Core.Access;

/// <summary>
/// A company's role. Every user has exactly one (<see cref="AppUser.RoleId"/>). Each company has one
/// Admin role (<see cref="IsAdmin"/>): it has every permission and sees every branch, and it can't be
/// edited or deleted. The company's other roles start as copies of the defaults and are its own to edit.
/// </summary>
public sealed class Role
{
    public const string AdminName = "Company Admin";

    /// <summary>The editable roles every new company starts with, besides Admin.</summary>
    public static readonly IReadOnlyList<string> DefaultNames =
        ["Executive", "Finance", "Operations", "Inventory & Supply", "Branch Manager"];

    public Guid Id { get; set; }
    public Guid CompanyId { get; set; }
    public required string Name { get; set; }
    public bool IsAdmin { get; set; }

    /// <summary>A new company's roles: its Admin role and a copy of each default.</summary>
    public static IEnumerable<Role> CreateDefaults(Guid companyId) =>
        DefaultNames.Select(name => new Role { Id = Guid.CreateVersion7(), CompanyId = companyId, Name = name })
            .Prepend(new Role { Id = Guid.CreateVersion7(), CompanyId = companyId, Name = AdminName, IsAdmin = true });
}

/// <summary>A branch the user may see. Ignored when <see cref="AppUser.AllBranches"/> is set.</summary>
public sealed class UserBranchScope
{
    public Guid CompanyId { get; set; }
    public Guid UserId { get; set; }
    public int BranchId { get; set; }
}
