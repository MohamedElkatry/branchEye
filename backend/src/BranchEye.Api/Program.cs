using BranchEye.Data;
using Serilog;

var builder = WebApplication.CreateBuilder(args);

builder.Host.UseSerilog((context, logger) => logger
    .ReadFrom.Configuration(context.Configuration)
    .Enrich.FromLogContext()
    .WriteTo.Console());

// The customer API connects as brancheye_app, which PostgreSQL row-level security restricts
// to the company in the current request's TenantContext.
var connectionString = builder.Configuration.GetConnectionString("BranchEye")
    ?? throw new InvalidOperationException("ConnectionStrings:BranchEye is not set.");
builder.Services.AddBranchEyeData(connectionString);

builder.Services.AddHealthChecks().AddDbContextCheck<BranchEyeDbContext>("postgres");
builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen(o => o.SwaggerDoc("v1", new() { Title = "BranchEye API", Version = "v1" }));

var app = builder.Build();

app.UseSerilogRequestLogging();

if (app.Environment.IsDevelopment())
{
    app.UseSwagger();
    app.UseSwaggerUI();
}

app.MapHealthChecks("/health");

app.Run();
