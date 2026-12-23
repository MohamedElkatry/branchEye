using BranchEye.Api.Auth;
using BranchEye.Core.Access;

namespace BranchEye.Api.Access;

/// <summary>Endpoint metadata: the permission an endpoint needs.</summary>
public sealed record RequiredPermission(string Key);

public static class PermissionCheck
{
    /// <summary>
    /// Marks an endpoint in the <c>/api</c> group as needing a permission. The group's one check
    /// (<see cref="CheckAsync"/>) enforces it. An endpoint with none is open to every signed-in user.
    /// </summary>
    public static TBuilder RequirePermission<TBuilder>(this TBuilder builder, string permissionKey)
        where TBuilder : IEndpointConventionBuilder
    {
        // Fail at startup, not at request time, on a key that isn't in the catalog.
        if (!Permissions.Exists(permissionKey))
            throw new ArgumentException($"'{permissionKey}' is not in Permissions.All.", nameof(permissionKey));
        return builder.WithMetadata(new RequiredPermission(permissionKey));
    }

    /// <summary>
    /// The permission check every <c>/api</c> endpoint goes through. Answers 403 unless the user has
    /// every permission the endpoint asks for.
    /// </summary>
    public static async ValueTask<object?> CheckAsync(EndpointFilterInvocationContext context, EndpointFilterDelegate next)
    {
        var http = context.HttpContext;
        var required = http.GetEndpoint()?.Metadata.GetOrderedMetadata<RequiredPermission>() ?? [];
        if (required.Count == 0)
            return await next(context);

        if (http.CurrentUser() is not { } user)
            return AuthEndpoints.Error(StatusCodes.Status401Unauthorized, "not_signed_in", "Sign in to continue.");

        var access = await http.RequestServices.GetRequiredService<AccessService>().GetAsync(user, http.RequestAborted);
        return required.All(p => access.Has(p.Key))
            ? await next(context)
            : AuthEndpoints.Error(StatusCodes.Status403Forbidden, "forbidden", "You don't have permission to do this.");
    }
}
