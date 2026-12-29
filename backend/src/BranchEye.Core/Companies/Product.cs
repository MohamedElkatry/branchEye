namespace BranchEye.Core.Companies;

/// <summary>Something the company sells. Its cost comes from its recipe, not from here.</summary>
public sealed class Product
{
    public int Id { get; set; }
    public Guid CompanyId { get; set; }
    /// <summary>Unique in the company, ignoring case. Sizes are separate products, such as Latte (Large).</summary>
    public required string Name { get; set; }
    public int CategoryId { get; set; }
    /// <summary>The menu price before VAT, in the company's currency, so it compares with net sales and cost.</summary>
    public decimal Price { get; set; }
    /// <summary>False: no longer sold. Products are never deleted, because past sales refer to them.</summary>
    public bool IsActive { get; set; } = true;
}
