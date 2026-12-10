using BranchEye.Core.Tenancy;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Design;
using Microsoft.Extensions.DependencyInjection;

namespace BranchEye.Data;

public static class BranchEyeDb
{
    public static DbContextOptionsBuilder Configure(DbContextOptionsBuilder options, string connectionString) =>
        options
            .UseNpgsql(connectionString, npgsql => npgsql.MigrationsHistoryTable("__ef_migrations_history", "public"))
            .UseSnakeCaseNamingConvention();

    public static IServiceCollection AddBranchEyeData(this IServiceCollection services, string connectionString)
    {
        services.AddScoped<TenantContext>();
        services.AddScoped<ITenantContext>(sp => sp.GetRequiredService<TenantContext>());
        services.AddDbContext<BranchEyeDbContext>((sp, options) =>
            Configure(options, connectionString)
                .AddInterceptors(new TenantConnectionInterceptor(sp.GetRequiredService<ITenantContext>())));
        return services;
    }
}

public sealed class DesignTimeDbContextFactory : IDesignTimeDbContextFactory<BranchEyeDbContext>
{
    public const string DefaultConnection =
        "Host=localhost;Port=5432;Database=brancheye;Username=brancheye_owner;Password=brancheye_owner_dev";

    public BranchEyeDbContext CreateDbContext(string[] args)
    {
        var connectionString = Environment.GetEnvironmentVariable("BRANCHEYE_MIGRATIONS_CONNECTION") ?? DefaultConnection;
        var options = new DbContextOptionsBuilder<BranchEyeDbContext>();
        BranchEyeDb.Configure(options, connectionString);
        return new BranchEyeDbContext(options.Options);
    }
}
