using BranchEye.Api.Access;

namespace BranchEye.Api.Auth;

public static class ApiGroup
{
    /// <summary>
    /// The route group for every customer endpoint: /api, signed-in users only, closed to a user who
    /// still has a temporary password until they choose their own (POST /api/auth/change-password),
    /// and passing through the permission check (<see cref="PermissionCheck.RequirePermission"/>).
    /// Branch data is filtered in the query with BranchFilter, using AccessService.
    /// </summary>
    public static RouteGroupBuilder MapBranchEyeApi(this IEndpointRouteBuilder app) =>
        app.MapGroup("/api")
            .RequireAuthorization()
            .AddEndpointFilter(async (context, next) =>
                context.HttpContext.CurrentUser() is { MustChangePassword: true }
                    ? AuthEndpoints.Error(StatusCodes.Status403Forbidden, "password_change_required",
                        "Choose a new password before you continue.")
                    : await next(context))
            .AddEndpointFilter(PermissionCheck.CheckAsync);
}
