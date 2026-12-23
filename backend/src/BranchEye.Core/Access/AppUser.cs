using Microsoft.AspNetCore.Identity;

namespace BranchEye.Core.Access;

/// <summary>
/// A customer's user. Belongs to exactly one company; the email is unique across the whole
/// product, so signing in needs no company picker.
/// </summary>
public sealed class AppUser : IdentityUser<Guid>
{
    public Guid CompanyId { get; set; }
    /// <summary>The user's one role, from their own company.</summary>
    public Guid RoleId { get; set; }
    public required string FullName { get; set; }
    public string? JobTitle { get; set; }
    /// <summary>Sees every branch of the company; user_branch_scope is skipped.</summary>
    public bool AllBranches { get; set; }
    /// <summary>Set for temporary passwords: nothing but a new password and 2FA setup is allowed.</summary>
    public bool MustChangePassword { get; set; }
    public DateTimeOffset? PasswordExpiresAt { get; set; }
    /// <summary>The platform admin who created this first Company Admin. Foreign key added with platform_admins.</summary>
    public Guid? CreatedByAdmin { get; set; }
    public DateTimeOffset? LastActiveAt { get; set; }
    /// <summary>Set while the user is deactivated: they can't sign in. Users are never deleted.</summary>
    public DateTimeOffset? DeactivatedAt { get; set; }
    public DateTimeOffset CreatedAt { get; set; }
}

/// <summary>An Identity token (authenticator key, recovery codes) tagged with the user's company.</summary>
public sealed class AppUserToken : IdentityUserToken<Guid>
{
    public Guid CompanyId { get; set; }
}
