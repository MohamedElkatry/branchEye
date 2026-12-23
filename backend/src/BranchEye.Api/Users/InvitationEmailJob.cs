using BranchEye.Api.Auth;
using BranchEye.Core.Tenancy;
using BranchEye.Data;
using Hangfire;
using Microsoft.EntityFrameworkCore;

namespace BranchEye.Api.Users;

/// <summary>
/// Sends an invitation in the background, so a slow mail server doesn't hold up the Users page and a
/// failed send is retried. The link is made here, so it is never stored with the job.
/// </summary>
public sealed class InvitationEmailJob(TenantContext tenant, BranchEyeDbContext db, AuthService auth)
{
    [AutomaticRetry(Attempts = 3)]
    [JobDisplayName("invitation email: user {1}")]
    public async Task RunAsync(Guid companyId, Guid userId, CancellationToken cancellationToken)
    {
        tenant.SetCompany(companyId);
        // Nothing to send if they were deactivated, or chose a password, before the job ran.
        var user = await db.Users.SingleOrDefaultAsync(
            u => u.CompanyId == companyId && u.Id == userId && u.DeactivatedAt == null && u.PasswordHash == null,
            cancellationToken);
        if (user is null)
            return;

        var companyName = await db.Companies.Where(c => c.Id == companyId).Select(c => c.Name).SingleAsync(cancellationToken);
        await auth.SendInvitationAsync(user, companyName, cancellationToken);
    }
}
