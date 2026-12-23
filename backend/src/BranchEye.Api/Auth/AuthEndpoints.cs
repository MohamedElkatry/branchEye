using BranchEye.Core.Access;
using Hangfire;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Identity;

namespace BranchEye.Api.Auth;

public sealed record LoginRequest(string? Email, string? Password);
public sealed record ChangePasswordRequest(string? CurrentPassword, string? NewPassword);
public sealed record ForgotPasswordRequest(string? Email);
public sealed record ResetPasswordRequest(string? Email, string? Token, string? NewPassword);

public sealed record AuthError(string Error, string Message, string[]? Details = null);

public static class AuthEndpoints
{
    public static IEndpointRouteBuilder MapAuthEndpoints(this IEndpointRouteBuilder app)
    {
        var auth = app.MapGroup("/api/auth").WithTags("Auth");

        auth.MapPost("/login", SignIn).AllowAnonymous();
        auth.MapPost("/forgot-password", ForgotPassword).AllowAnonymous();
        auth.MapPost("/reset-password", ResetPassword).AllowAnonymous();

        auth.MapGet("/me", Me).RequireAuthorization();
        auth.MapPost("/change-password", ChangePassword).RequireAuthorization();
        auth.MapPost("/logout", SignOut).RequireAuthorization();

        return app;
    }

    private static async Task<IResult> SignIn(
        LoginRequest request, AuthService auth, SignInManager<AppUser> signInManager, HttpContext http,
        CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(request.Email) || string.IsNullOrEmpty(request.Password))
            return Error(StatusCodes.Status400BadRequest, "invalid_request", "Enter your email and password.");

        var user = await auth.FindForSignInAsync(request.Email, cancellationToken);
        if (user is null)
            return InvalidCredentials();

        var result = await signInManager.CheckPasswordSignInAsync(user, request.Password, lockoutOnFailure: true);
        if (result.IsLockedOut)
            return LockedOut(user, signInManager.Options.Lockout.DefaultLockoutTimeSpan);
        if (!result.Succeeded)
            return InvalidCredentials();

        // Only after the password is right, so it reveals nothing to someone who doesn't know it.
        // CheckPasswordSignInAsync doesn't ask for a second factor, so a 2FA account must not get in here.
        if (user.TwoFactorEnabled)
            return Error(StatusCodes.Status403Forbidden, "two_factor_unsupported",
                "This account uses two-factor sign-in, which BranchEye doesn't support yet.");

        await signInManager.SignInAsync(user, isPersistent: false);
        await auth.RecordSignInAsync(user, http.Connection.RemoteIpAddress, cancellationToken);
        return TypedResults.Ok(await auth.DescribeAsync(user, cancellationToken));
    }

    private static async Task<IResult> Me(HttpContext http, AuthService auth, CancellationToken cancellationToken) =>
        http.CurrentUser() is { } user
            ? TypedResults.Ok(await auth.DescribeAsync(user, cancellationToken))
            : NotSignedIn();

    private static async Task<IResult> ChangePassword(
        ChangePasswordRequest request, HttpContext http, AuthService auth, UserManager<AppUser> users,
        SignInManager<AppUser> signInManager, CancellationToken cancellationToken)
    {
        if (http.CurrentUser() is not { } user)
            return NotSignedIn();
        if (string.IsNullOrEmpty(request.CurrentPassword) || string.IsNullOrEmpty(request.NewPassword))
            return Error(StatusCodes.Status400BadRequest, "invalid_request", "Enter your current password and a new one.");

        user.MustChangePassword = false;
        user.PasswordExpiresAt = null;

        var result = await users.ChangePasswordAsync(user, request.CurrentPassword, request.NewPassword);
        if (!result.Succeeded)
            return PasswordRejected(result);

        await signInManager.SignInAsync(user, isPersistent: false);
        await auth.AuditAsync(user, "password_change", http.Connection.RemoteIpAddress, cancellationToken);
        return TypedResults.Ok(await auth.DescribeAsync(user, cancellationToken));
    }

    private static async Task<IResult> ForgotPassword(
        ForgotPasswordRequest request, AuthService auth, IBackgroundJobClient jobs, CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(request.Email))
            return Error(StatusCodes.Status400BadRequest, "invalid_request", "Enter your email.");

        if (await auth.FindForSignInAsync(request.Email, cancellationToken) is { } user)
            jobs.Enqueue<PasswordResetEmailJob>(j => j.RunAsync(user.CompanyId, user.Id, CancellationToken.None));

        return Results.Accepted();
    }

    private static async Task<IResult> ResetPassword(
        ResetPasswordRequest request, AuthService auth, UserManager<AppUser> users, HttpContext http,
        CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(request.Email) || string.IsNullOrEmpty(request.Token)
            || string.IsNullOrEmpty(request.NewPassword))
            return Error(StatusCodes.Status400BadRequest, "invalid_request", "Enter a new password.");

        var user = await auth.FindForSignInAsync(request.Email, cancellationToken);
        if (user is null)
            return InvalidLink();

        var result = await users.ResetPasswordAsync(user, request.Token, request.NewPassword);
        if (!result.Succeeded)
            return result.Errors.Any(e => e.Code == nameof(IdentityErrorDescriber.InvalidToken))
                ? InvalidLink()
                : PasswordRejected(result);

        user.EmailConfirmed = true;
        user.MustChangePassword = false;
        user.PasswordExpiresAt = null;
        user.AccessFailedCount = 0;
        user.LockoutEnd = null;
        await users.UpdateAsync(user);
        await auth.AuditAsync(user, "password_reset", http.Connection.RemoteIpAddress, cancellationToken);
        return Results.NoContent();
    }

    private static async Task<IResult> SignOut(HttpContext http, AuthService auth, CancellationToken cancellationToken)
    {
        var user = http.CurrentUser();
        await http.SignOutAsync(IdentityConstants.ApplicationScheme);
        if (user is not null)
            await auth.AuditAsync(user, "sign_out", http.Connection.RemoteIpAddress, cancellationToken);
        return Results.NoContent();
    }

    internal static IResult Error(int status, string code, string message, string[]? details = null) =>
        TypedResults.Json(new AuthError(code, message, details), statusCode: status);

    private static IResult NotSignedIn() =>
        Error(StatusCodes.Status401Unauthorized, "not_signed_in", "Sign in to continue.");

    private static IResult InvalidCredentials() =>
        Error(StatusCodes.Status401Unauthorized, "invalid_credentials", "The email or password is wrong.");

    /// <summary>How long until the lockout ends, from the user's lockout end, else the configured lockout length.</summary>
    private static IResult LockedOut(AppUser user, TimeSpan lockoutTimeSpan)
    {
        var remaining = user.LockoutEnd is { } end ? end - DateTimeOffset.UtcNow : lockoutTimeSpan;
        var minutes = Math.Max(1, (int)Math.Ceiling(remaining.TotalMinutes));
        return Error(StatusCodes.Status423Locked, "locked_out",
            $"Too many failed attempts. Try again in {minutes} {(minutes == 1 ? "minute" : "minutes")}.");
    }

    private static IResult InvalidLink() =>
        Error(StatusCodes.Status400BadRequest, "invalid_link",
            "This link has expired or has already been used. Ask for a new one.");

    private static IResult PasswordRejected(IdentityResult result) =>
        result.Errors.Any(e => e.Code == nameof(IdentityErrorDescriber.PasswordMismatch))
            ? Error(StatusCodes.Status400BadRequest, "wrong_password", "Your current password is wrong.")
            : Error(StatusCodes.Status400BadRequest, "password_rejected", "Choose a different password.",
                result.Errors.Select(e => e.Description).ToArray());
}
