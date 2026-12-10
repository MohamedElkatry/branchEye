using BranchEye.Core.Companies;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;

namespace BranchEye.Data.Configurations;

internal sealed class CompanyConfiguration : IEntityTypeConfiguration<Company>
{
    public void Configure(EntityTypeBuilder<Company> b)
    {
        b.ToTable("companies", t =>
        {
            t.HasCheckConstraint("ck_companies_fiscal_year_start_month", "fiscal_year_start_month BETWEEN 1 AND 12");
            t.HasCheckConstraint("ck_companies_currency", "currency ~ '^[A-Z]{3}$'");
            t.HasCheckConstraint("ck_companies_country", "country ~ '^[A-Z]{2}$'");
        });
        b.HasKey(c => c.Id);
        b.Property(c => c.Id).HasDefaultValueSql("uuidv7()");
        b.HasIndex(c => c.Slug).IsUnique();
        b.Property(c => c.CreatedAt).HasDefaultValueSql("now()");
    }
}

internal sealed class BranchConfiguration : IEntityTypeConfiguration<Branch>
{
    public void Configure(EntityTypeBuilder<Branch> b)
    {
        b.ToTable("branches");
        b.HasKey(x => x.Id);
        b.Property(x => x.Id).UseIdentityAlwaysColumn();
        // Lets every child table reference (company_id, branch_id), so a row can never
        // point at another company's branch.
        b.HasAlternateKey(x => new { x.CompanyId, x.Id });
        b.HasIndex(x => new { x.CompanyId, x.Code }).IsUnique();
        b.HasOne<Company>().WithMany().HasForeignKey(x => x.CompanyId).OnDelete(DeleteBehavior.Restrict);
    }
}
