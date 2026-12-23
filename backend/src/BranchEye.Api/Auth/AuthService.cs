using System.Net;
using BranchEye.Api.Access;
using BranchEye.Api.Email;
using BranchEye.Core.Access;
using BranchEye.Core.Tenancy;
using BranchEye.Data;
using Microsoft.AspNetCore.Identity;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Options;

namespace BranchEye.Api.Auth;

/// <summary>What the web app knows about the signed-in user (GET /api/auth/me, and the sign-in response).</summary>
public sealed record SessionUser(
    Guid Id,
    string Email,
    string FullName,
    string? JobTitle,
    Guid CompanyId,
    string CompanyName,
    SessionRole Role,
    // The permission keys the user has (all of them for an admin), so the web app can hide what they can't use.
    string[] Permissions,
    bool AllBranches,
    bool MustChangePassword);

/// <summary>The user's one role. IsAdmin: every permission and every branch.</summary>
public sealed record SessionRole(Guid Id, string Name, bool IsAdmin);

public sealed class AuthService(
    BranchEyeDbContext db,
    TenantContext tenant,
    UserManager<AppUser> users,
    AccessService accessService,
    IEmailSender emailSender,
    IOptions<AuthOptions> options)
{
    /// <summary>
    /// Finds a user by email before anyone has signed in, and makes that user's company the tenant
    /// for the rest of the request. Returns null when no user has this email, or the user is deactivated,
    /// so sign-in, forgotten passwords and emailed links all treat a deactivated account as missing.
    /// </summary>
    public async Task<AppUser?> FindForSignInAsync(string email, CancellationToken cancellationToken)
    {
        email = email.Trim();
        var companyId = await FindLoginCompanyAsync(email, cancellationToken);
        if (companyId is null)
            return null;

        tenant.SetCompany(companyId.Value);
        return await users.FindByEmailAsync(email) is { DeactivatedAt: null } user ? user : null;
    }

    /// <summary>
    /// Row-level security hides every user until the company is known. app.find_login_company is
    /// the one way across companies: for an email it returns only the company id. Everything after
    /// that reads the user normally, under row-level security.
    /// </summary>
    private async Task<Guid?> FindLoginCompanyAsync(string email, CancellationToken cancellationToken)
    {
        var normalizedEmail = users.NormalizeEmail(email);
        if (string.IsNullOrEmpty(normalizedEmail))
            return null;

        // Opened and closed here, so the next query opens the connection again and
        // TenantConnectionInterceptor applies the company that the caller sets next.
        await db.Database.OpenConnectionAsync(cancellationToken);
        try
        {
            await using var command = db.Database.GetDbConnection().CreateCommand();
            command.CommandText = "SELECT app.find_login_company(@normalized_email)";
            var parameter = command.CreateParameter();
            parameter.ParameterName = "normalized_email";
            parameter.Value = normalizedEmail;
            command.Parameters.Add(parameter);
            return await command.ExecuteScalarAsync(cancellationToken) as Guid?;
        }
        finally
        {
            await db.Database.CloseConnectionAsync();
        }
    }

    public async Task<SessionUser> DescribeAsync(AppUser user, CancellationToken cancellationToken)
    {
        var companyName = await db.Companies
            .Where(c => c.Id == user.CompanyId)
            .Select(c => c.Name)
            .SingleAsync(cancellationToken);
        var role = await db.Roles
            .Where(r => r.CompanyId == user.CompanyId && r.Id == user.RoleId)
            .Select(r => new SessionRole(r.Id, r.Name, r.IsAdmin))
            .SingleAsync(cancellationToken);
        var access = await accessService.GetAsync(user, cancellationToken);
        return new SessionUser(user.Id, EmailOf(user), user.FullName, user.JobTitle, user.CompanyId, companyName,
            role, access.PermissionKeys.Order().ToArray(), user.AllBranches, user.MustChangePassword);
    }

    /// <summary>
    /// Creates a user with no password, to be invited with <see cref="SendInvitationAsync"/>.
    /// Emails are unique across all companies; row-level security would hide another company's user
    /// from Identity's own check, so this asks app.find_login_company first. The role must be one of
    /// the company's own: the (company_id, role_id) foreign key rejects any other.
    /// </summary>
    public async Task<(AppUser? User, IdentityResult Result)> CreateUserAsync(
        Guid companyId, Guid roleId, string email, string fullName, CancellationToken cancellationToken)
    {
        email = email.Trim();
        if (await FindLoginCompanyAsync(email, cancellationToken) is not null)
            return (null, IdentityResult.Failed(users.ErrorDescriber.DuplicateEmail(email)));

        var user = new AppUser
        {
            Id = Guid.CreateVersion7(),
            CompanyId = companyId,
            RoleId = roleId,
            UserName = email,
            Email = email,
            FullName = fullName.Trim(),
            AllBranches = true,
        };
        var result = await users.CreateAsync(user);
        return (result.Succeeded ? user : null, result);
    }

    public async Task SendInvitationAsync(AppUser user, string companyName, CancellationToken cancellationToken)
    {
        var link = await PasswordLinkAsync(user, "accept-invitation");
        await emailSender.SendAsync(EmailOf(user), $"Your BranchEye account for {companyName}", $"""
            Hello {user.FullName},

            You have a BranchEye account for {companyName}. Set your password and sign in here:
            {link}

            The link works for {AuthServiceCollectionExtensions.LinkLifetime.TotalDays:0} days.
            """, cancellationToken);
    }

    public async Task SendPasswordResetAsync(AppUser user, CancellationToken cancellationToken)
    {
        var link = await PasswordLinkAsync(user, "set-password");
        await emailSender.SendAsync(EmailOf(user), "Reset your BranchEye password", $"""
            Hello {user.FullName},

            Someone asked to reset the password of your BranchEye account. Choose a new password here:
            {link}

            The link works for {AuthServiceCollectionExtensions.LinkLifetime.TotalDays:0} days. If you didn't ask, ignore this email: your password stays the same.
            """, cancellationToken);
    }

    /// <summary>
    /// A link to one of the web app's two pages for choosing a password. Identity's password-reset token
    /// serves invitations too, because a new user simply has no password yet; only the page differs.
    /// </summary>
    private async Task<string> PasswordLinkAsync(AppUser user, string page)
    {
        var token = await users.GeneratePasswordResetTokenAsync(user);
        var baseUrl = options.Value.AppBaseUrl.TrimEnd('/');
        return $"{baseUrl}/{page}?email={Uri.EscapeDataString(EmailOf(user))}&token={Uri.EscapeDataString(token)}";
    }

    /// <summary>Saves a sign-in: the user's last-active time and an audit log row.</summary>
    public async Task RecordSignInAsync(AppUser user, IPAddress? ip, CancellationToken cancellationToken)
    {
        user.LastActiveAt = DateTimeOffset.UtcNow;
        AddAudit(user, "sign_in", ip);
        await db.SaveChangesAsync(cancellationToken);
    }

    public async Task AuditAsync(AppUser user, string action, IPAddress? ip, CancellationToken cancellationToken)
    {
        AddAudit(user, action, ip);
        await db.SaveChangesAsync(cancellationToken);
    }

    private void AddAudit(AppUser user, string action, IPAddress? ip) =>
        db.AuditLog.Add(new AuditLogEntry { CompanyId = user.CompanyId, UserId = user.Id, Action = action, Ip = ip });

    private static string EmailOf(AppUser user) =>
        user.Email ?? throw new InvalidOperationException($"User {user.Id} has no email.");
}
