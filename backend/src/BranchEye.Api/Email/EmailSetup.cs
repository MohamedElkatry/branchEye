using MimeKit;

namespace BranchEye.Api.Email;

public static class EmailSetup
{
    /// <summary>
    /// SMTP when Email:Smtp:Host is set, in any environment. Without it, Development writes emails to
    /// the console, and other environments log that nothing was sent.
    /// </summary>
    public static IServiceCollection AddBranchEyeEmail(
        this IServiceCollection services, IConfiguration configuration, IHostEnvironment environment)
    {
        var section = configuration.GetSection(SmtpOptions.Section);
        services.AddOptions<SmtpOptions>()
            .Bind(section)
            .Validate(o => o.Host.Length > 0 || (o.Username.Length == 0 && o.Password.Length == 0),
                "Email:Smtp:Host is missing, but a username or password is set.")
            .Validate(o => o.Host.Length == 0 || MailboxAddress.TryParse(o.FromAddress, out _),
                "Email:Smtp:FromAddress must be the address that emails come from.")
            .Validate(o => (o.Username.Length == 0) == (o.Password.Length == 0),
                "Set both Email:Smtp:Username and Email:Smtp:Password, or neither.")
            .Validate(o => o.AllowedRecipients.All(a => a.Contains('@')),
                "Each of Email:Smtp:AllowedRecipients must be an address (a@example.com) or a domain (@example.com).")
            .ValidateOnStart();

        if (!string.IsNullOrEmpty(section[nameof(SmtpOptions.Host)]))
            services.AddSingleton<IEmailSender, SmtpEmailSender>();
        else if (environment.IsDevelopment())
            services.AddSingleton<IEmailSender, LogEmailSender>();
        else
            services.AddSingleton<IEmailSender, UnconfiguredEmailSender>();
        return services;
    }
}
