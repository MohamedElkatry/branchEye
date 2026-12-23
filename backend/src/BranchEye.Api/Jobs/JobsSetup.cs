using Hangfire;
using Hangfire.PostgreSql;

namespace BranchEye.Api.Jobs;

/// <summary>
/// Background jobs, run by Hangfire inside the API. To add one: implement <see cref="ICompanyJob"/>,
/// register it in <see cref="AddBranchEyeJobs"/>, and give it a cron schedule in Jobs:Schedules.
/// </summary>
public static class JobsSetup
{
    /// <summary>Created by the BackgroundJobs migration. Hangfire creates and upgrades its own tables in it.</summary>
    private const string Schema = "hangfire";

    private static readonly string[] JobNames = [AuditTestJob.Name];

    public static IServiceCollection AddBranchEyeJobs(this IServiceCollection services, string connectionString)
    {
        services.AddHangfire(config => config
            .SetDataCompatibilityLevel(CompatibilityLevel.Version_180)
            .UseSimpleAssemblyNameTypeSerializer()
            .UseRecommendedSerializerSettings()
            .UsePostgreSqlStorage(
                postgres => postgres.UseNpgsqlConnection(connectionString),
                new PostgreSqlStorageOptions
                {
                    SchemaName = Schema,
                    // Keeps a long job claimed while it runs; otherwise it would start again after 30 minutes.
                    UseSlidingInvisibilityTimeout = true,
                    // Someone may be waiting for a password-reset email, so don't wait the default 15 seconds.
                    QueuePollInterval = TimeSpan.FromSeconds(3),
                }));
        services.AddHangfireServer(options => options.WorkerCount = 5);

        services.AddScoped<CompanyJobRunner>();
        services.AddKeyedScoped<ICompanyJob, AuditTestJob>(AuditTestJob.Name);
        return services;
    }

    /// <summary>Applies Jobs:Schedules (job name → cron, in UTC). A job with no schedule there is taken off the schedule.</summary>
    public static void ScheduleBranchEyeJobs(this WebApplication app)
    {
        var schedules = app.Configuration.GetSection("Jobs:Schedules").Get<Dictionary<string, string>>() ?? [];
        if (schedules.Keys.Except(JobNames).FirstOrDefault() is { } unknown)
            throw new InvalidOperationException($"Jobs:Schedules has an unknown job, '{unknown}'.");

        var recurring = app.Services.GetRequiredService<IRecurringJobManager>();
        foreach (var name in JobNames)
        {
            if (schedules.TryGetValue(name, out var cron) && !string.IsNullOrWhiteSpace(cron))
                recurring.AddOrUpdate<CompanyJobRunner>(
                    name, r => r.QueueForEveryCompanyAsync(name, CancellationToken.None), cron);
            else
                recurring.RemoveIfExists(name);
        }
    }
}
