namespace BranchEye.Api.Email;

public interface IEmailSender
{
    Task SendAsync(string to, string subject, string body, CancellationToken cancellationToken);
}

/// <summary>
/// Development only: writes each email to the console instead of sending it, so you can open the
/// link yourself. Never use it in production: the links in these emails let anyone set the password.
/// </summary>
public sealed class LogEmailSender(ILogger<LogEmailSender> logger) : IEmailSender
{
    public Task SendAsync(string to, string subject, string body, CancellationToken cancellationToken)
    {
        logger.LogWarning("Development email, not sent. To: {To}. Subject: {Subject}{NewLine}{Body}",
            to, subject, Environment.NewLine, body);
        return Task.CompletedTask;
    }
}

/// <summary>Outside development, until an email provider is chosen: records that nothing was sent.</summary>
public sealed class UnconfiguredEmailSender(ILogger<UnconfiguredEmailSender> logger) : IEmailSender
{
    public Task SendAsync(string to, string subject, string body, CancellationToken cancellationToken)
    {
        logger.LogError("No email provider is configured, so \"{Subject}\" to {To} was not sent.", subject, to);
        return Task.CompletedTask;
    }
}
