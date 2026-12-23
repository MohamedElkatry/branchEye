using System.Net;
using MailKit;
using MailKit.Net.Smtp;
using MailKit.Security;
using Microsoft.Extensions.Options;
using MimeKit;

namespace BranchEye.Api.Email;

public sealed class SmtpOptions
{
    public const string Section = "Email:Smtp";

    /// <summary>The mail server, such as smtp.gmail.com. Empty: SMTP is off.</summary>
    public string Host { get; set; } = "";
    /// <summary>587 upgrades to TLS after connecting; 465 uses TLS from the start.</summary>
    public int Port { get; set; } = 587;
    public string Username { get; set; } = "";
    /// <summary>A secret: set it with user-secrets or an environment variable, never in appsettings.</summary>
    public string Password { get; set; } = "";
    public string FromAddress { get; set; } = "";
    public string FromName { get; set; } = "BranchEye";
    /// <summary>
    /// For test environments: the only addresses ("a@example.com") or domains ("@example.com") that
    /// get email. Empty: everyone does.
    /// </summary>
    public string[] AllowedRecipients { get; set; } = [];

    public bool Allows(string recipient) =>
        AllowedRecipients.Length == 0 || AllowedRecipients.Any(allowed => allowed.StartsWith('@')
            ? recipient.EndsWith(allowed, StringComparison.OrdinalIgnoreCase)
            : recipient.Equals(allowed, StringComparison.OrdinalIgnoreCase));
}

/// <summary>Sends email through any SMTP server. Never logs the body: its links let anyone set the password.</summary>
public sealed class SmtpEmailSender(IOptions<SmtpOptions> options, ILogger<SmtpEmailSender> logger) : IEmailSender
{
    private const int TimeoutMilliseconds = 20_000;

    public async Task SendAsync(string to, string subject, string body, CancellationToken cancellationToken)
    {
        var smtp = options.Value;
        if (!smtp.Allows(to))
        {
            logger.LogWarning("Email not sent: {To} is not in Email:Smtp:AllowedRecipients", to);
            return;
        }

        using var message = new MimeMessage();
        message.From.Add(new MailboxAddress(smtp.FromName, smtp.FromAddress));
        message.To.Add(new MailboxAddress("", to));
        message.Subject = subject;
        message.Body = new TextPart("plain") { Text = body };

        using var client = new SmtpClient { Timeout = TimeoutMilliseconds };
        await client.ConnectAsync(smtp.Host, smtp.Port, SecurityFor(smtp), cancellationToken);
        if (smtp.Username.Length > 0)
            await client.AuthenticateAsync(smtp.Username, smtp.Password, cancellationToken);
        await client.SendAsync(new SendRequest(message), cancellationToken);
        logger.LogInformation("Email sent to {To}", to);

        // The server has accepted the email, so a failure to say goodbye must not cause a second one.
        try
        {
            await client.DisconnectAsync(quit: true, cancellationToken);
        }
        catch (Exception e)
        {
            logger.LogDebug(e, "The mail server closed the connection early");
        }
    }

    /// <summary>TLS always, except to a mail catcher on this machine.</summary>
    private static SecureSocketOptions SecurityFor(SmtpOptions smtp)
    {
        if (smtp.Port == 465)
            return SecureSocketOptions.SslOnConnect;
        var isThisMachine = smtp.Host.Equals("localhost", StringComparison.OrdinalIgnoreCase)
            || (IPAddress.TryParse(smtp.Host, out var ip) && IPAddress.IsLoopback(ip));
        return isThisMachine ? SecureSocketOptions.StartTlsWhenAvailable : SecureSocketOptions.StartTls;
    }
}
