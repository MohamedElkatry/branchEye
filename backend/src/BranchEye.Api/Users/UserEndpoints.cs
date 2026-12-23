using BranchEye.Api.Access;
using BranchEye.Api.Auth;
using BranchEye.Core.Access;
using BranchEye.Data;
using Microsoft.EntityFrameworkCore;

namespace BranchEye.Api.Users;

/// <summary>For a role that isn't Admin: either AllBranches, or at least one id in BranchIds. The Admin role ignores both.</summary>
public sealed record InviteUserRequest(
    string? Email, string? FullName, string? JobTitle, Guid RoleId, bool AllBranches, int[]? BranchIds);

/// <summary>Replaces all of these fields. The email can't be changed.</summary>
public sealed record UpdateUserRequest(
    string? FullName, string? JobTitle, Guid RoleId, bool AllBranches, int[]? BranchIds);

/// <summary>The Users page's API. Everything here needs users.manage, which only the Admin role has.</summary>
public static class UserEndpoints
{
    public static RouteGroupBuilder MapUserEndpoints(this RouteGroupBuilder api)
    {
        var users = api.MapGroup("/users").WithTags("Users").RequirePermission(Permissions.UsersManage);

        users.MapGet("/", (HttpContext http, UserService service, CancellationToken cancellationToken) =>
            service.ListAsync(Actor(http).CompanyId, cancellationToken));

        users.MapPost("/", async (InviteUserRequest request, HttpContext http, UserService service, CancellationToken cancellationToken) =>
            Answer(await service.InviteAsync(Actor(http), request, Ip(http), cancellationToken), StatusCodes.Status201Created));

        users.MapPut("/{id:guid}", async (Guid id, UpdateUserRequest request, HttpContext http, UserService service, CancellationToken cancellationToken) =>
            Answer(await service.UpdateAsync(Actor(http), id, request, Ip(http), cancellationToken)));

        users.MapPost("/{id:guid}/resend-invitation", async (Guid id, HttpContext http, UserService service, CancellationToken cancellationToken) =>
            Answer(await service.ResendInvitationAsync(Actor(http), id, Ip(http), cancellationToken)));

        users.MapPost("/{id:guid}/deactivate", async (Guid id, HttpContext http, UserService service, CancellationToken cancellationToken) =>
            Answer(await service.DeactivateAsync(Actor(http), id, Ip(http), cancellationToken)));

        users.MapPost("/{id:guid}/reactivate", async (Guid id, HttpContext http, UserService service, CancellationToken cancellationToken) =>
            Answer(await service.ReactivateAsync(Actor(http), id, Ip(http), cancellationToken)));

        // The roles to choose from when inviting or editing a user. Editing roles comes in M7.
        api.MapGet("/roles", async (HttpContext http, BranchEyeDbContext db, CancellationToken cancellationToken) =>
            {
                var companyId = Actor(http).CompanyId;
                return await db.Roles
                    .Where(r => r.CompanyId == companyId)
                    .OrderByDescending(r => r.IsAdmin).ThenBy(r => r.Name)
                    .Select(r => new SessionRole(r.Id, r.Name, r.IsAdmin))
                    .ToListAsync(cancellationToken);
            })
            .WithTags("Users")
            .RequirePermission(Permissions.UsersManage);

        return api;
    }

    // The permission check has already turned away requests with no signed-in user.
    private static AppUser Actor(HttpContext http) =>
        http.CurrentUser() ?? throw new InvalidOperationException("This endpoint needs a signed-in user.");

    private static System.Net.IPAddress? Ip(HttpContext http) => http.Connection.RemoteIpAddress;

    private static IResult Answer(UserResult result, int successStatus = StatusCodes.Status200OK) =>
        result.Failure is { } failure
            ? AuthEndpoints.Error(failure.Status, failure.Code, failure.Message)
            : TypedResults.Json(result.User, statusCode: successStatus);
}
