using BranchEye.Api.Admin;
using BranchEye.Api.Auth;
using BranchEye.Api.Branches;
using BranchEye.Api.Companies;
using BranchEye.Api.Email;
using BranchEye.Api.Jobs;
using BranchEye.Api.Products;
using BranchEye.Api.Settings;
using BranchEye.Api.Users;
using BranchEye.Data;
using Hangfire;
using Serilog;

// `dotnet run -- create-company ...` runs an admin command (Admin/AdminCommands.cs) instead of the API.
var isAdminCommand = AdminCommands.IsCommand(args);
var builder = WebApplication.CreateBuilder(isAdminCommand ? Array.Empty<string>() : args);

builder.Host.UseSerilog((context, logger) => logger
    .ReadFrom.Configuration(context.Configuration)
    .Enrich.FromLogContext()
    .WriteTo.Console());

// The customer API connects as brancheye_app, which PostgreSQL row-level security restricts
// to the company in the current request's TenantContext. Admin commands connect as
// brancheye_admin, which works across companies.
var connectionName = isAdminCommand ? "Admin" : "BranchEye";
var connectionString = builder.Configuration.GetConnectionString(connectionName)
    ?? throw new InvalidOperationException($"ConnectionStrings:{connectionName} is not set.");
builder.Services.AddBranchEyeData(connectionString);
builder.Services.AddBranchEyeAuth(builder.Configuration, builder.Environment);
builder.Services.AddBranchEyeEmail(builder.Configuration, builder.Environment);
if (!isAdminCommand)
{
    builder.Services.AddBranchEyeJobs(connectionString);
    // Queues its emails as background jobs, which admin commands don't have.
    builder.Services.AddScoped<UserService>();
}

builder.Services.AddHealthChecks().AddDbContextCheck<BranchEyeDbContext>("postgres");
builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen(o => o.SwaggerDoc("v1", new() { Title = "BranchEye API", Version = "v1" }));

var app = builder.Build();

if (isAdminCommand)
    return await AdminCommands.RunAsync(app.Services, args);

app.UseSerilogRequestLogging();

if (app.Environment.IsDevelopment())
{
    app.UseSwagger();
    app.UseSwaggerUI();
}

// Signs the request in from its cookie and sets its company (Auth/CompanySession.cs).
app.UseAuthentication();
app.UseAuthorization();

app.MapHealthChecks("/health");
app.MapAuthEndpoints();
// Development only: Hangfire's dashboard shows every company's jobs, and customers must never reach it.
if (app.Environment.IsDevelopment())
    app.MapHangfireDashboard("/hangfire");
// Every customer endpoint goes in this group (Auth/ApiGroup.cs).
var api = app.MapBranchEyeApi();
api.MapUserEndpoints();
api.MapCompanyEndpoints();
api.MapSettingsEndpoints();
api.MapCompanyListEndpoints();
api.MapBranchEndpoints();
api.MapProductEndpoints();

app.ScheduleBranchEyeJobs();

app.Run();
return 0;
