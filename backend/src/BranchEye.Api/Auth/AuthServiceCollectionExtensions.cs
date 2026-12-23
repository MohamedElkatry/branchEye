using BranchEye.Api.Access;
using BranchEye.Api.Email;
using BranchEye.Core.Access;
using BranchEye.Data;
using Microsoft.AspNetCore.DataProtection;
using Microsoft.AspNetCore.Identity;

namespace BranchEye.Api.Auth;

public sealed class AuthOptions
{
    public const string Section = "Auth";

    /// <summary>Where the web app runs. Invitation and password-reset links point here.</summary>
    public string AppBaseUrl { get; set; } = "";
}

public static class AuthServiceCollectionExtensions
{
    /// <summary>A sign-in ends after this long without a request. Each request restarts the clock.</summary>
    public static readonly TimeSpan SessionIdleTimeout = TimeSpan.FromHours(12);

    /// <summary>How long invitation and password-reset links work. The emails say so.</summary>
    public static readonly TimeSpan LinkLifetime = TimeSpan.FromDays(3);

    /// <summary>
    /// ASP.NET Core Identity for <see cref="AppUser"/> plus a sign-in cookie. The cookie carries the
    /// user's company; <see cref="CompanySession"/> turns it into the request's tenant.
    /// </summary>
    public static IServiceCollection AddBranchEyeAuth(
        this IServiceCollection services, IConfiguration configuration, IHostEnvironment environment)
    {
        services.AddOptions<AuthOptions>()
            .Bind(configuration.GetSection(AuthOptions.Section))
            .Validate(o => Uri.TryCreate(o.AppBaseUrl, UriKind.Absolute, out _),
                "Auth:AppBaseUrl must be the web app's full URL, such as https://app.example.com.")
            .ValidateOnStart();

        services.AddIdentityCore<AppUser>(options =>
            {
                // Length over character rules (NIST SP 800-63B): 10+ characters, not one or two repeated.
                options.Password.RequiredLength = 10;
                options.Password.RequiredUniqueChars = 4;
                options.Password.RequireDigit = false;
                options.Password.RequireLowercase = false;
                options.Password.RequireUppercase = false;
                options.Password.RequireNonAlphanumeric = false;

                options.Lockout.AllowedForNewUsers = true;
                options.Lockout.MaxFailedAccessAttempts = 5;
                options.Lockout.DefaultLockoutTimeSpan = TimeSpan.FromMinutes(2);

                options.User.RequireUniqueEmail = true;
            })
            .AddEntityFrameworkStores<BranchEyeDbContext>()
            .AddSignInManager()
            .AddDefaultTokenProviders();

        services.AddScoped<IUserClaimsPrincipalFactory<AppUser>, AppUserClaimsPrincipalFactory>();
        // Data Protection encrypts the cookie and the emailed tokens. One application name lets the API
        // accept links made by the admin commands, whatever folder each runs from.
        services.AddDataProtection().SetApplicationName("BranchEye");
        services.Configure<DataProtectionTokenProviderOptions>(o => o.TokenLifespan = LinkLifetime);
        services.AddScoped<AuthService>();
        services.AddScoped<AccessService>();

        if (environment.IsDevelopment())
            services.AddSingleton<IEmailSender, LogEmailSender>();
        else
            services.AddSingleton<IEmailSender, UnconfiguredEmailSender>();

        services.AddAuthentication(IdentityConstants.ApplicationScheme)
            .AddCookie(IdentityConstants.ApplicationScheme, options =>
            {
                options.Cookie.Name = "brancheye_session";
                options.Cookie.HttpOnly = true;
                options.Cookie.SameSite = SameSiteMode.Lax;
                options.Cookie.SecurePolicy = environment.IsDevelopment()
                    ? CookieSecurePolicy.SameAsRequest
                    : CookieSecurePolicy.Always;
                options.ExpireTimeSpan = SessionIdleTimeout;
                options.SlidingExpiration = true;

                options.Events.OnValidatePrincipal = CompanySession.ValidatePrincipalAsync;
                // An API: answer 401 and 403 instead of redirecting to a login page.
                options.Events.OnRedirectToLogin = context =>
                {
                    context.Response.StatusCode = StatusCodes.Status401Unauthorized;
                    return Task.CompletedTask;
                };
                options.Events.OnRedirectToAccessDenied = context =>
                {
                    context.Response.StatusCode = StatusCodes.Status403Forbidden;
                    return Task.CompletedTask;
                };
            });
        services.AddAuthorization();

        return services;
    }
}
