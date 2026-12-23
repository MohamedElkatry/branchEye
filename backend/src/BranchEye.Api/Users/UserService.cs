using System.Net;
using System.Text.Json;
using BranchEye.Api.Auth;
using BranchEye.Core.Access;
using BranchEye.Data;
using Hangfire;
using Microsoft.AspNetCore.Identity;
using Microsoft.EntityFrameworkCore;
using Npgsql;

namespace BranchEye.Api.Users;

/// <summary>A user as the Users page shows them.</summary>
/// <param name="Status">invited (no password chosen yet), active or deactivated.</param>
/// <param name="BranchIds">The branches they see. Empty when AllBranches is true.</param>
public sealed record UserDetails(
    Guid Id,
    string Email,
    string FullName,
    string? JobTitle,
    SessionRole Role,
    bool AllBranches,
    int[] BranchIds,
    string Status,
    DateTimeOffset? LastActiveAt,
    DateTimeOffset CreatedAt);

public sealed record UserFailure(int Status, string Code, string Message);

/// <summary>The user after the change, or why nothing was changed.</summary>
public sealed record UserResult(UserDetails? User, UserFailure? Failure)
{
    public static implicit operator UserResult(UserDetails user) => new(user, null);
    public static implicit operator UserResult(UserFailure failure) => new(null, failure);
}

/// <summary>
/// Manages a company's users. Row-level security already limits every query to the signed-in user's
/// company; the company filters are kept so the queries mean the same thing for any database account.
/// </summary>
public sealed class UserService(
    BranchEyeDbContext db,
    UserManager<AppUser> users,
    AuthService auth,
    IBackgroundJobClient jobs)
{
    private static readonly UserFailure NotFound =
        new(StatusCodes.Status404NotFound, "user_not_found", "This user doesn't exist.");

    private static readonly UserFailure LastAdmin =
        new(StatusCodes.Status409Conflict, "last_admin", "The company needs at least one active admin.");

    public Task<List<UserDetails>> ListAsync(Guid companyId, CancellationToken cancellationToken) =>
        Describe(db.Users.Where(u => u.CompanyId == companyId)).ToListAsync(cancellationToken);

    public async Task<UserResult> InviteAsync(
        AppUser actor, InviteUserRequest request, IPAddress? ip, CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(request.Email))
            return Invalid("Enter an email.");
        if (string.IsNullOrWhiteSpace(request.FullName))
            return Invalid("Enter a name.");
        var (access, failure) = await CheckAccessAsync(
            actor.CompanyId, request.RoleId, request.AllBranches, request.BranchIds, cancellationToken);
        if (access is null)
            return failure!;

        // The user, their branches and the audit row together, or none of them.
        await using var transaction = await db.Database.BeginTransactionAsync(cancellationToken);
        AppUser? user;
        IdentityResult result;
        try
        {
            (user, result) = await auth.CreateUserAsync(
                actor.CompanyId, access.Role.Id, request.Email, request.FullName, cancellationToken);
        }
        catch (DbUpdateException e) when (e.InnerException is PostgresException { SqlState: PostgresErrorCodes.UniqueViolation })
        {
            // Someone else added the same email after CreateUserAsync checked it.
            return EmailTaken();
        }
        if (user is null)
            return result.Errors.Any(e => e.Code is nameof(IdentityErrorDescriber.DuplicateEmail) or nameof(IdentityErrorDescriber.DuplicateUserName))
                ? EmailTaken()
                : Invalid("Enter a valid email.");

        user.JobTitle = Clean(request.JobTitle);
        user.AllBranches = access.AllBranches;
        SetBranches(user, [], access.BranchIds);
        AddAudit(actor, "user_invite", user, ip, new { user.Email, Role = access.Role.Name, access.AllBranches, access.BranchIds });
        await db.SaveChangesAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);

        QueueInvitation(user);
        return await DescribeAsync(user, cancellationToken);
    }

    public async Task<UserResult> UpdateAsync(
        AppUser actor, Guid id, UpdateUserRequest request, IPAddress? ip, CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(request.FullName))
            return Invalid("Enter a name.");
        var (access, failure) = await CheckAccessAsync(
            actor.CompanyId, request.RoleId, request.AllBranches, request.BranchIds, cancellationToken);
        if (access is null)
            return failure!;

        await using var transaction = await db.Database.BeginTransactionAsync(cancellationToken);
        await LockCompanyUsersAsync(actor.CompanyId, cancellationToken);
        var user = await FindAsync(actor.CompanyId, id, cancellationToken);
        if (user is null)
            return NotFound;

        if (user.RoleId != access.Role.Id)
        {
            if (user.Id == actor.Id)
                return new UserFailure(StatusCodes.Status409Conflict, "own_account", "You can't change your own role.");
            if (!access.Role.IsAdmin && !await HasOtherActiveAdminAsync(user, cancellationToken))
                return LastAdmin;
        }

        var oldRoleId = user.RoleId;
        var oldBranches = await db.UserBranchScopes
            .Where(s => s.CompanyId == user.CompanyId && s.UserId == user.Id)
            .ToListAsync(cancellationToken);
        user.FullName = request.FullName.Trim();
        user.JobTitle = Clean(request.JobTitle);
        user.RoleId = access.Role.Id;
        user.AllBranches = access.AllBranches;
        SetBranches(user, oldBranches, access.BranchIds);
        AddAudit(actor, oldRoleId == user.RoleId ? "user_update" : "role_change", user, ip,
            new { OldRoleId = oldRoleId, user.RoleId, Role = access.Role.Name, access.AllBranches, access.BranchIds });

        // Through Identity, not SaveChanges: it changes the concurrency stamp, so a password reset that
        // read this user before the change can't write the old values back.
        if (!(await users.UpdateAsync(user)).Succeeded)
            return ChangedMeanwhile();
        await transaction.CommitAsync(cancellationToken);
        return await DescribeAsync(user, cancellationToken);
    }

    public async Task<UserResult> ResendInvitationAsync(
        AppUser actor, Guid id, IPAddress? ip, CancellationToken cancellationToken)
    {
        var user = await FindAsync(actor.CompanyId, id, cancellationToken);
        if (user is null)
            return NotFound;
        if (user.DeactivatedAt is not null || user.PasswordHash is not null)
            return new UserFailure(StatusCodes.Status409Conflict, "not_invited",
                "Only a user who hasn't accepted their invitation yet can get a new one.");

        AddAudit(actor, "user_invite_resend", user, ip);
        await db.SaveChangesAsync(cancellationToken);
        QueueInvitation(user);
        return await DescribeAsync(user, cancellationToken);
    }

    /// <summary>
    /// Stops a user signing in. Users are never deleted, because the audit log and their work refer to
    /// them. The new security stamp ends their sessions and any link already emailed to them.
    /// </summary>
    public async Task<UserResult> DeactivateAsync(
        AppUser actor, Guid id, IPAddress? ip, CancellationToken cancellationToken)
    {
        if (id == actor.Id)
            return new UserFailure(StatusCodes.Status409Conflict, "own_account", "You can't deactivate your own account.");

        await using var transaction = await db.Database.BeginTransactionAsync(cancellationToken);
        await LockCompanyUsersAsync(actor.CompanyId, cancellationToken);
        var user = await FindAsync(actor.CompanyId, id, cancellationToken);
        if (user is null)
            return NotFound;
        if (user.DeactivatedAt is null)
        {
            if (!await HasOtherActiveAdminAsync(user, cancellationToken))
                return LastAdmin;

            user.DeactivatedAt = DateTimeOffset.UtcNow;
            AddAudit(actor, "user_deactivate", user, ip);
            if (!(await users.UpdateSecurityStampAsync(user)).Succeeded)
                return ChangedMeanwhile();
            await transaction.CommitAsync(cancellationToken);
        }
        return await DescribeAsync(user, cancellationToken);
    }

    /// <summary>Lets a user sign in again with their old password. One who never chose a password needs a new invitation.</summary>
    public async Task<UserResult> ReactivateAsync(
        AppUser actor, Guid id, IPAddress? ip, CancellationToken cancellationToken)
    {
        var user = await FindAsync(actor.CompanyId, id, cancellationToken);
        if (user is null)
            return NotFound;
        if (user.DeactivatedAt is not null)
        {
            user.DeactivatedAt = null;
            AddAudit(actor, "user_reactivate", user, ip);
            if (!(await users.UpdateAsync(user)).Succeeded)
                return ChangedMeanwhile();
        }
        return await DescribeAsync(user, cancellationToken);
    }

    private sealed record Access(SessionRole Role, bool AllBranches, int[] BranchIds);

    /// <summary>Checks that the role and branches are the company's own. The Admin role always sees every branch.</summary>
    private async Task<(Access? Access, UserFailure? Failure)> CheckAccessAsync(
        Guid companyId, Guid roleId, bool allBranches, int[]? branchIds, CancellationToken cancellationToken)
    {
        var role = await db.Roles
            .Where(r => r.CompanyId == companyId && r.Id == roleId)
            .Select(r => new SessionRole(r.Id, r.Name, r.IsAdmin))
            .SingleOrDefaultAsync(cancellationToken);
        if (role is null)
            return (null, Invalid("Choose one of the company's roles."));
        if (role.IsAdmin || allBranches)
            return (new Access(role, true, []), null);

        var ids = (branchIds ?? []).Distinct().Order().ToArray();
        if (ids.Length == 0)
            return (null, Invalid("Choose at least one branch, or all branches."));
        var known = await db.Branches.CountAsync(b => b.CompanyId == companyId && ids.Contains(b.Id), cancellationToken);
        return known == ids.Length
            ? (new Access(role, false, ids), null)
            : (null, Invalid("Choose only the company's own branches."));
    }

    /// <summary>
    /// Until the transaction ends, makes other role changes and deactivations in the company wait. Without
    /// it, two admins removing each other at the same moment could leave the company with no admin.
    /// </summary>
    private Task LockCompanyUsersAsync(Guid companyId, CancellationToken cancellationToken) =>
        db.Database.ExecuteSqlAsync(
            $"SELECT 1 FROM app.roles WHERE company_id = {companyId} AND is_admin FOR NO KEY UPDATE", cancellationToken);

    /// <summary>Whether someone besides this user can still manage the company: an admin who has a password and isn't deactivated.</summary>
    private Task<bool> HasOtherActiveAdminAsync(AppUser user, CancellationToken cancellationToken) =>
        db.Users.AnyAsync(u => u.CompanyId == user.CompanyId && u.Id != user.Id
            && u.DeactivatedAt == null && u.PasswordHash != null
            && db.Roles.Any(r => r.CompanyId == u.CompanyId && r.Id == u.RoleId && r.IsAdmin), cancellationToken);

    private Task<AppUser?> FindAsync(Guid companyId, Guid id, CancellationToken cancellationToken) =>
        db.Users.SingleOrDefaultAsync(u => u.CompanyId == companyId && u.Id == id, cancellationToken);

    private void SetBranches(AppUser user, List<UserBranchScope> current, int[] branchIds)
    {
        db.UserBranchScopes.RemoveRange(current.Where(s => !branchIds.Contains(s.BranchId)));
        db.UserBranchScopes.AddRange(branchIds.Except(current.Select(s => s.BranchId))
            .Select(id => new UserBranchScope { CompanyId = user.CompanyId, UserId = user.Id, BranchId = id }));
    }

    private void QueueInvitation(AppUser user) =>
        jobs.Enqueue<InvitationEmailJob>(j => j.RunAsync(user.CompanyId, user.Id, CancellationToken.None));

    private void AddAudit(AppUser actor, string action, AppUser user, IPAddress? ip, object? details = null) =>
        db.AuditLog.Add(new AuditLogEntry
        {
            CompanyId = actor.CompanyId,
            UserId = actor.Id,
            Action = action,
            EntityType = "user",
            EntityId = user.Id.ToString(),
            Details = details is null ? null : JsonSerializer.Serialize(details, JsonSerializerOptions.Web),
            Ip = ip,
        });

    private Task<UserDetails> DescribeAsync(AppUser user, CancellationToken cancellationToken) =>
        Describe(db.Users.Where(u => u.CompanyId == user.CompanyId && u.Id == user.Id)).SingleAsync(cancellationToken);

    private IQueryable<UserDetails> Describe(IQueryable<AppUser> source) =>
        from u in source
        join r in db.Roles on new { u.CompanyId, u.RoleId } equals new { r.CompanyId, RoleId = r.Id }
        orderby u.FullName, u.Id
        select new UserDetails(
            u.Id,
            u.Email!,
            u.FullName,
            u.JobTitle,
            new SessionRole(r.Id, r.Name, r.IsAdmin),
            r.IsAdmin || u.AllBranches,
            db.UserBranchScopes
                .Where(s => s.CompanyId == u.CompanyId && s.UserId == u.Id && !r.IsAdmin && !u.AllBranches)
                .OrderBy(s => s.BranchId)
                .Select(s => s.BranchId)
                .ToArray(),
            u.DeactivatedAt != null ? "deactivated" : u.PasswordHash == null ? "invited" : "active",
            u.LastActiveAt,
            u.CreatedAt);

    private static string? Clean(string? value) => string.IsNullOrWhiteSpace(value) ? null : value.Trim();

    private static UserFailure Invalid(string message) =>
        new(StatusCodes.Status400BadRequest, "invalid_request", message);

    private static UserFailure EmailTaken() =>
        new(StatusCodes.Status409Conflict, "email_taken", "This email already has a BranchEye account.");

    private static UserFailure ChangedMeanwhile() =>
        new(StatusCodes.Status409Conflict, "changed_meanwhile", "This user was just changed by someone else. Try again.");
}
