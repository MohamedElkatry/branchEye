namespace BranchEye.Core.Companies;

/// <summary>
/// An entry in one of the short lists a company keeps for itself. Entries are turned off, never
/// deleted, because past records refer to them.
/// </summary>
public abstract class CompanyListItem
{
    public int Id { get; set; }
    public Guid CompanyId { get; set; }
    /// <summary>Unique in the company's list, ignoring case.</summary>
    public required string Name { get; set; }
    /// <summary>False: no longer offered for new records, but still named on old ones.</summary>
    public bool IsActive { get; set; } = true;
}

/// <summary>What an expense is for, such as rent or salaries.</summary>
public sealed class CostCenter : CompanyListItem
{
    /// <summary>What every new company starts with.</summary>
    public static readonly IReadOnlyList<string> DefaultNames =
        ["Raw Materials", "Salaries", "Rent", "Utilities", "Marketing", "Maintenance"];
}

/// <summary>Why stock was wasted, chosen when logging waste.</summary>
public sealed class WasteReason : CompanyListItem
{
    /// <summary>What every new company starts with.</summary>
    public static readonly IReadOnlyList<string> DefaultNames =
        ["Overproduction", "Expiration", "Spoilage", "Customer Return", "Other"];
}
