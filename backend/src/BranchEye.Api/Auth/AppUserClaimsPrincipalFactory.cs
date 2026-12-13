using System.Security.Claims;
using BranchEye.Core.Access;
using Microsoft.AspNetCore.Identity;
using Microsoft.Extensions.Options;

namespace BranchEye.Api.Auth;

public static class BranchEyeClaims
{
    /// <summary>The signed-in user's company. Every request runs for this company only.</summary>
    public const string CompanyId = "brancheye:company_id";
}

/// <summary>
/// The claims stored in the sign-in cookie. Written by hand rather than with Identity's default
/// factory, which also reads the user-claims table that BranchEye doesn't have.
/// </summary>
public sealed class AppUserClaimsPrincipalFactory(IOptions<IdentityOptions> options) : IUserClaimsPrincipalFactory<AppUser>
{
    public Task<ClaimsPrincipal> CreateAsync(AppUser user)
    {
        var types = options.Value.ClaimsIdentity;
        var identity = new ClaimsIdentity(IdentityConstants.ApplicationScheme, types.UserNameClaimType, types.RoleClaimType);
        identity.AddClaim(new Claim(types.UserIdClaimType, user.Id.ToString()));
        identity.AddClaim(new Claim(types.UserNameClaimType, user.UserName ?? user.Id.ToString()));
        identity.AddClaim(new Claim(types.SecurityStampClaimType,
            user.SecurityStamp ?? throw new InvalidOperationException($"User {user.Id} has no security stamp.")));
        identity.AddClaim(new Claim(BranchEyeClaims.CompanyId, user.CompanyId.ToString()));
        return Task.FromResult(new ClaimsPrincipal(identity));
    }
}
