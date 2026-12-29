using BranchEye.Core.Companies;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;

namespace BranchEye.Data.Configurations;

/// <summary>
/// The unique index on (company_id, lower(name)) is in the BasicData migration, because EF Core can't
/// describe an index on an expression.
/// </summary>
internal sealed class ProductConfiguration : IEntityTypeConfiguration<Product>
{
    public void Configure(EntityTypeBuilder<Product> b)
    {
        b.ToTable("products", t => t.HasCheckConstraint("ck_products_price", "price >= 0"));
        b.HasKey(p => p.Id);
        b.Property(p => p.Id).UseIdentityAlwaysColumn();
        b.Property(p => p.Price).HasPrecision(14, 2);
        // Lets other tables reference (company_id, id), so a row can never point at another company's product.
        b.HasAlternateKey(p => new { p.CompanyId, p.Id });
        b.HasOne<Company>().WithMany().HasForeignKey(p => p.CompanyId).OnDelete(DeleteBehavior.Restrict);
        // Includes the company, so a product can't be put in another company's category.
        b.HasOne<ProductCategory>().WithMany()
            .HasForeignKey(p => new { p.CompanyId, p.CategoryId })
            .HasPrincipalKey(c => new { c.CompanyId, c.Id })
            .OnDelete(DeleteBehavior.Restrict);
    }
}
