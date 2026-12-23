using System.Security.Claims;
using BranchEye.Core.Access;
using BranchEye.Core.Tenancy;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Authentication.Cookies;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Identity;
using Microsoft.Extensions.Options;

namespace BranchEye.Api.Auth;

/// <summary>
/// Turns the sign-in cookie into the request's company. The server encrypted and signed the cookie
/// at sign-in, so the browser can't change the company in it, and nothing else in the request can
/// set the company.
/// </summary>
public static class CompanySession
{
    private const string CurrentUserKey = "BranchEye.CurrentUser";

    /// <summary>
    /// Runs on each request that sends a sign-in cookie. Sets the company, then checks that the user
    /// still exists, isn't deactivated and has the same security stamp: changing
    /// or resetting the password changes the stamp, which signs out every other browser.
    /// </summary>
    public static async Task ValidatePrincipalAsync(CookieValidatePrincipalContext context)
    {
        // Anonymous endpoints (sign-in, password reset) take the company from the email instead.
        // Skipping here also lets someone who is signed in to one account sign in to another.
        if (context.HttpContext.GetEndpoint()?.Metadata.GetMetadata<IAllowAnonymous>() is not null)
            return;

        var services = context.HttpContext.RequestServices;
        var claimTypes = services.GetRequiredService<IOptions<IdentityOptions>>().Value.ClaimsIdentity;
        var principal = context.Principal;

        if (principal is not null
            && Guid.TryParse(principal.FindFirstValue(BranchEyeClaims.CompanyId), out var companyId)
            && principal.FindFirstValue(claimTypes.UserIdClaimType) is { } userId
            && principal.FindFirstValue(claimTypes.SecurityStampClaimType) is { } stamp)
        {
            services.GetRequiredService<TenantContext>().SetCompany(companyId);
            var user = await services.GetRequiredService<UserManager<AppUser>>().FindByIdAsync(userId);
            if (user is not null && user.CompanyId == companyId && user.DeactivatedAt is null && user.SecurityStamp == stamp)
            {
                context.HttpContext.Items[CurrentUserKey] = user;
                return;
            }
        }

        context.RejectPrincipal();
        await context.HttpContext.SignOutAsync(IdentityConstants.ApplicationScheme);
    }

    /// <summary>The signed-in user, read from the database for this request. Null on anonymous endpoints.</summary>
    public static AppUser? CurrentUser(this HttpContext httpContext) =>
        httpContext.Items[CurrentUserKey] as AppUser;
}
