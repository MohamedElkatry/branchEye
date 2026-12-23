using BranchEye.Core.Tenancy;
using BranchEye.Data;
using Hangfire;
using Microsoft.EntityFrameworkCore;

namespace BranchEye.Api.Jobs;

/// <summary>
/// Work that runs in the background for one company at a time. Inject what it needs: by the time it
/// runs, its scope is already set to the company, so row-level security applies as it does to a request.
/// It may be retried after a failure, so running it twice must be safe.
/// </summary>
public interface ICompanyJob
{
    Task RunAsync(Guid companyId, CancellationToken cancellationToken);
}

/// <summary>What Hangfire calls. Its schedule queues one run per company, so each company succeeds, fails and retries alone.</summary>
public sealed class CompanyJobRunner(
    IServiceProvider services,
    BranchEyeDbContext db,
    TenantContext tenant,
    IBackgroundJobClient queue,
    ILogger<CompanyJobRunner> logger)
{
    /// <summary>Queues the job for every open company. The next scheduled time is its retry.</summary>
    [AutomaticRetry(Attempts = 0)]
    [JobDisplayName("{0}: queue for every company")]
    public async Task QueueForEveryCompanyAsync(string jobName, CancellationToken cancellationToken)
    {
        // No company is set here, so row-level security hides them all; this function returns only their ids.
        var companyIds = await db.Database
            .SqlQuery<Guid>($"SELECT app.open_company_ids() AS \"Value\"")
            .ToListAsync(cancellationToken);

        foreach (var companyId in companyIds)
            queue.Enqueue<CompanyJobRunner>(r => r.RunAsync(jobName, companyId, CancellationToken.None));
    }

    /// <summary>Runs the job for one company, unless the same job is still running for it.</summary>
    [AutomaticRetry(Attempts = 3)]
    [JobDisplayName("{0}: company {1}")]
    public async Task RunAsync(string jobName, Guid companyId, CancellationToken cancellationToken)
    {
        tenant.SetCompany(companyId);
        var job = services.GetRequiredKeyedService<ICompanyJob>(jobName);

        // A PostgreSQL session lock: held while this connection stays open, and released by PostgreSQL
        // itself if the server dies.
        var lockKey = $"{jobName}:{companyId}";
        await db.Database.OpenConnectionAsync(cancellationToken);
        try
        {
            var locked = await db.Database
                .SqlQuery<bool>($"SELECT pg_try_advisory_lock(hashtextextended({lockKey}, 0)) AS \"Value\"")
                .SingleAsync(cancellationToken);
            if (!locked)
            {
                logger.LogWarning("Skipped {Job} for company {CompanyId}: its previous run hasn't finished", jobName, companyId);
                return;
            }

            try
            {
                await job.RunAsync(companyId, cancellationToken);
            }
            finally
            {
                await db.Database.ExecuteSqlAsync(
                    $"SELECT pg_advisory_unlock(hashtextextended({lockKey}, 0))", CancellationToken.None);
            }
        }
        finally
        {
            await db.Database.CloseConnectionAsync();
        }
    }
}
