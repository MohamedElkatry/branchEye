using BranchEye.Core.Access;
using BranchEye.Core.Companies;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;

namespace BranchEye.Data.Configurations;

internal sealed class AppUserConfiguration : IEntityTypeConfiguration<AppUser>
{
    public void Configure(EntityTypeBuilder<AppUser> b)
    {
        b.ToTable("users");
        b.Property(u => u.Id).HasDefaultValueSql("uuidv7()");
        b.HasAlternateKey(u => new { u.CompanyId, u.Id });
        b.HasOne<Company>().WithMany().HasForeignKey(u => u.CompanyId).OnDelete(DeleteBehavior.Restrict);

        // One email, one company: unique across the whole product.
        b.Property(u => u.Email).IsRequired();
        b.Property(u => u.NormalizedEmail).IsRequired();
        b.HasIndex(u => u.NormalizedEmail).HasDatabaseName("ix_users_normalized_email").IsUnique();
        b.HasIndex(u => u.NormalizedUserName).HasDatabaseName("ix_users_normalized_user_name");
        b.Property(u => u.CreatedAt).HasDefaultValueSql("now()");
    }
}

internal sealed class AppUserTokenConfiguration : IEntityTypeConfiguration<AppUserToken>
{
    public void Configure(EntityTypeBuilder<AppUserToken> b)
    {
        b.ToTable("user_tokens");

        // Replace Identity's user_id-only foreign key with one that includes the company.
        foreach (var fk in b.Metadata.GetForeignKeys().Where(fk => fk.PrincipalEntityType.ClrType == typeof(AppUser)).ToList())
            b.Metadata.RemoveForeignKey(fk);
        b.HasOne<AppUser>().WithMany()
            .HasForeignKey(t => new { t.CompanyId, t.UserId })
            .HasPrincipalKey(u => new { u.CompanyId, u.Id })
            .OnDelete(DeleteBehavior.Cascade);
    }
}

internal sealed class RoleConfiguration : IEntityTypeConfiguration<Role>
{
    public void Configure(EntityTypeBuilder<Role> b)
    {
        b.ToTable("roles");
        b.HasKey(r => r.Id);
        b.HasData(
            new Role { Id = Role.CompanyAdmin, Name = "Company Admin" },
            new Role { Id = Role.Executive, Name = "Executive" },
            new Role { Id = Role.Finance, Name = "Finance" },
            new Role { Id = Role.Operations, Name = "Operations" },
            new Role { Id = Role.Inventory, Name = "Inventory & Supply" },
            new Role { Id = Role.BranchManager, Name = "Branch Manager" });
    }
}

internal sealed class UserRoleConfiguration : IEntityTypeConfiguration<UserRole>
{
    public void Configure(EntityTypeBuilder<UserRole> b)
    {
        b.ToTable("user_roles");
        b.HasKey(x => new { x.UserId, x.RoleId });
        b.HasOne<AppUser>().WithMany()
            .HasForeignKey(x => new { x.CompanyId, x.UserId })
            .HasPrincipalKey(u => new { u.CompanyId, u.Id })
            .OnDelete(DeleteBehavior.Cascade);
        b.HasOne<Role>().WithMany().HasForeignKey(x => x.RoleId).OnDelete(DeleteBehavior.Restrict);
    }
}

internal sealed class UserBranchScopeConfiguration : IEntityTypeConfiguration<UserBranchScope>
{
    public void Configure(EntityTypeBuilder<UserBranchScope> b)
    {
        b.ToTable("user_branch_scope");
        b.HasKey(x => new { x.UserId, x.BranchId });
        b.HasOne<AppUser>().WithMany()
            .HasForeignKey(x => new { x.CompanyId, x.UserId })
            .HasPrincipalKey(u => new { u.CompanyId, u.Id })
            .OnDelete(DeleteBehavior.Cascade);
        b.HasOne<Branch>().WithMany()
            .HasForeignKey(x => new { x.CompanyId, x.BranchId })
            .HasPrincipalKey(br => new { br.CompanyId, br.Id })
            .OnDelete(DeleteBehavior.Cascade);
    }
}

internal sealed class AuditLogEntryConfiguration : IEntityTypeConfiguration<AuditLogEntry>
{
    public void Configure(EntityTypeBuilder<AuditLogEntry> b)
    {
        b.ToTable("audit_log");
        b.HasKey(x => x.Id);
        b.Property(x => x.Id).UseIdentityAlwaysColumn();
        b.Property(x => x.Details).HasColumnType("jsonb");
        b.Property(x => x.CreatedAt).HasDefaultValueSql("now()");
        b.HasIndex(x => new { x.CompanyId, x.CreatedAt });
        b.HasOne<Company>().WithMany().HasForeignKey(x => x.CompanyId).OnDelete(DeleteBehavior.Restrict);
        b.HasOne<AppUser>().WithMany().HasForeignKey(x => x.UserId).OnDelete(DeleteBehavior.Restrict);
    }
}
