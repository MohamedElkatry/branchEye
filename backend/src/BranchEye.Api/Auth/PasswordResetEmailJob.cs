using BranchEye.Core.Access;
using BranchEye.Core.Tenancy;
using Hangfire;
using Microsoft.AspNetCore.Identity;

namespace BranchEye.Api.Auth;

/// <summary>
/// Sends the password-reset email in the background. The request answers equally fast, with the same
/// result, whether or not the email has an account, and a failed send is retried. The link is made
/// here, so it is never stored with the job.
/// </summary>
public sealed class PasswordResetEmailJob(TenantContext tenant, UserManager<AppUser> users, AuthService auth)
{
    [AutomaticRetry(Attempts = 3)]
    [JobDisplayName("password-reset email: user {1}")]
    public async Task RunAsync(Guid companyId, Guid userId, CancellationToken cancellationToken)
    {
        tenant.SetCompany(companyId);
        if (await users.FindByIdAsync(userId.ToString()) is { } user)
            await auth.SendPasswordResetAsync(user, cancellationToken);
    }
}
