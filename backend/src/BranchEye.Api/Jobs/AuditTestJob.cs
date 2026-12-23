using BranchEye.Core.Access;
using BranchEye.Data;

namespace BranchEye.Api.Jobs;

public sealed class AuditTestJob(BranchEyeDbContext db) : ICompanyJob
{
    public const string Name = "audit-test";

    public async Task RunAsync(Guid companyId, CancellationToken cancellationToken)
    {
        db.AuditLog.Add(new AuditLogEntry { CompanyId = companyId, Action = "job_test" });
        await db.SaveChangesAsync(cancellationToken);
    }
}
