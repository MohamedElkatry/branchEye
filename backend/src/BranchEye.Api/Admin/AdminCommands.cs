using BranchEye.Api.Auth;
using BranchEye.Core.Access;
using BranchEye.Core.Companies;
using BranchEye.Data;
using Microsoft.AspNetCore.Identity;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Options;

namespace BranchEye.Api.Admin;

public static class AdminCommands
{
    private const string Usage = """
        Run from backend/:
          dotnet run --project src/BranchEye.Api -- create-company --name "Demo Group" --slug demo --owner-email owner@example.com --owner-name "Owner Name"
          dotnet run --project src/BranchEye.Api -- invite-user --company demo --email someone@example.com --name "Someone" (--role "Finance" | --admin)
        create-company also takes --owner-phone. The owner is the company's contact and becomes its first Company Admin,
        unless --admin-email and --admin-name (both, or neither) name someone else to be the admin.
        """;

    public static bool IsCommand(string[] args) => args is ["create-company" or "invite-user", ..];

    public static async Task<int> RunAsync(IServiceProvider services, string[] args)
    {
        if (!SettingsAreValid(services))
            return 1;

        await using var scope = services.CreateAsyncScope();
        try
        {
            return args[0] switch
            {
                "create-company" => await CreateCompanyAsync(scope.ServiceProvider, args),
                _ => await InviteUserAsync(scope.ServiceProvider, args),
            };
        }
        catch (ArgumentException e)
        {
            return Fail(e.Message);
        }
    }

    /// <summary>
    /// Runs the settings checks that the API runs at startup (ValidateOnStart). Admin commands never start
    /// the host, so without this a bad setting such as Auth:AppBaseUrl would only fail after a command had
    /// already saved its changes, when it builds the invitation link.
    /// </summary>
    private static bool SettingsAreValid(IServiceProvider services)
    {
        try
        {
            services.GetService<IStartupValidator>()?.Validate();
            return true;
        }
        catch (Exception e) when (e is OptionsValidationException or AggregateException)
        {
            var failures = e is AggregateException aggregate
                ? aggregate.InnerExceptions.Select(inner => inner.Message)
                : [e.Message];
            Console.Error.WriteLine("Fix these settings first; nothing was changed:");
            foreach (var failure in failures)
                Console.Error.WriteLine($"  {failure}");
            return false;
        }
    }

    /// <summary>
    /// Creates a company with its roles (Admin and the defaults) and default settings, records its owner contact, and invites
    /// its first Company Admin: the owner, or someone else given with --admin-email and --admin-name.
    /// </summary>
    private static async Task<int> CreateCompanyAsync(IServiceProvider services, string[] args)
    {
        var name = Option(args, "--name");
        var slug = Option(args, "--slug");
        var ownerEmail = Option(args, "--owner-email");
        var ownerName = Option(args, "--owner-name");
        var ownerPhone = OptionalOption(args, "--owner-phone");
        var adminEmailOption = OptionalOption(args, "--admin-email");
        var adminNameOption = OptionalOption(args, "--admin-name");
        // One person's email and name: never the owner's name on someone else's email.
        if ((adminEmailOption is null) != (adminNameOption is null))
            return Fail("Give both --admin-email and --admin-name, or neither.");
        var adminEmail = adminEmailOption ?? ownerEmail;
        var adminName = adminNameOption ?? ownerName;

        var db = services.GetRequiredService<BranchEyeDbContext>();
        var auth = services.GetRequiredService<AuthService>();
        if (await db.Companies.AnyAsync(c => c.Slug == slug))
            return Fail($"A company with the slug '{slug}' already exists.");

        // Company, roles, settings and first admin together, or none of them.
        await using var transaction = await db.Database.BeginTransactionAsync();
        var company = new Company
        {
            Id = Guid.CreateVersion7(),
            Name = name,
            Slug = slug,
            OwnerName = ownerName,
            OwnerEmail = ownerEmail,
            OwnerPhone = ownerPhone,
        };
        var roles = Role.CreateDefaults(company.Id).ToList();
        db.Companies.Add(company);
        db.Roles.AddRange(roles);
        db.CompanySettings.Add(new CompanySettings { CompanyId = company.Id });
        db.CostCenters.AddRange(CostCenter.DefaultNames.Select(n => new CostCenter { CompanyId = company.Id, Name = n }));
        db.WasteReasons.AddRange(WasteReason.DefaultNames.Select(n => new WasteReason { CompanyId = company.Id, Name = n }));
        db.SalesChannels.AddRange(SalesChannel.DefaultNames.Select(n => new SalesChannel { CompanyId = company.Id, Name = n }));
        db.PaymentMethods.AddRange(PaymentMethod.DefaultNames.Select(n => new PaymentMethod { CompanyId = company.Id, Name = n }));
        await db.SaveChangesAsync();
        var adminRole = roles.Single(r => r.IsAdmin);
        var (admin, result) = await auth.CreateUserAsync(company.Id, adminRole.Id, adminEmail, adminName, CancellationToken.None);
        if (admin is null)
            return Fail(Describe(result));
        await transaction.CommitAsync();

        Console.WriteLine($"Created {company.Name} ({company.Slug}) with {admin.Email} as Company Admin.");
        return await InviteAsync(auth, admin, company.Name);
    }

    /// <summary>
    /// Invites one more user to an existing company, with one of its roles: --role picks it by name,
    /// --admin picks the Admin role.
    /// </summary>
    private static async Task<int> InviteUserAsync(IServiceProvider services, string[] args)
    {
        var slug = Option(args, "--company");
        var email = Option(args, "--email");
        var name = Option(args, "--name");
        var roleName = OptionalOption(args, "--role");
        var admin = args.Contains("--admin");
        if (admin == (roleName is not null))
            return Fail("Give either --role <name> or --admin.");

        var db = services.GetRequiredService<BranchEyeDbContext>();
        var auth = services.GetRequiredService<AuthService>();
        var company = await db.Companies.SingleOrDefaultAsync(c => c.Slug == slug);
        if (company is null)
            return Fail($"No company has the slug '{slug}'.");

        // brancheye_admin bypasses row-level security, so the company filter here is what keeps
        // this to the company's own roles.
        var roles = await db.Roles.Where(r => r.CompanyId == company.Id).OrderBy(r => r.Name).ToListAsync();
        var role = admin
            ? roles.SingleOrDefault(r => r.IsAdmin)
            : roles.SingleOrDefault(r => string.Equals(r.Name, roleName, StringComparison.OrdinalIgnoreCase));
        if (role is null)
            return Fail($"{company.Name} has no role '{roleName ?? Role.AdminName}'. Its roles: {string.Join(", ", roles.Select(r => r.Name))}.");

        var (user, result) = await auth.CreateUserAsync(company.Id, role.Id, email, name, CancellationToken.None);
        if (user is null)
            return Fail(Describe(result));

        Console.WriteLine($"Added {user.Email} to {company.Name} as {role.Name}.");
        return await InviteAsync(auth, user, company.Name);
    }

    /// <summary>The user is already saved here, so a failed email says how to get them a link instead of undoing it.</summary>
    private static async Task<int> InviteAsync(AuthService auth, AppUser user, string companyName)
    {
        try
        {
            await auth.SendInvitationAsync(user, companyName, CancellationToken.None);
            return 0;
        }
        catch (Exception e)
        {
            Console.Error.WriteLine($"The account was created, but the invitation email wasn't sent: {e.Message}");
            Console.Error.WriteLine($"Fix the Email:Smtp settings, then use \"Forgot password\" on the sign-in page with {user.Email} to send a link.");
            return 1;
        }
    }

    private static string Option(string[] args, string name)
    {
        var index = Array.IndexOf(args, name);
        if (index < 0 || index + 1 >= args.Length || string.IsNullOrWhiteSpace(args[index + 1]) || args[index + 1].StartsWith("--"))
            throw new ArgumentException($"Missing {name} <value>.");
        return args[index + 1].Trim();
    }

    private static string? OptionalOption(string[] args, string name) =>
        args.Contains(name) ? Option(args, name) : null;

    private static string Describe(IdentityResult result) =>
        string.Join(" ", result.Errors.Select(e => e.Description));

    private static int Fail(string message)
    {
        Console.Error.WriteLine(message);
        Console.Error.WriteLine(Usage);
        return 1;
    }
}
