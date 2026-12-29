namespace BranchEye.Core.Companies;

public sealed class Branch
{
    public int Id { get; set; }
    public Guid CompanyId { get; set; }
    /// <summary>Short and unique in the company, such as JED01. Kept in upper case.</summary>
    public required string Code { get; set; }
    public required string Name { get; set; }
    public string? City { get; set; }
    public string? Street { get; set; }
    public TimeOnly? OpensAt { get; set; }
    /// <summary>Earlier than <see cref="OpensAt"/> when the branch closes after midnight.</summary>
    public TimeOnly? ClosesAt { get; set; }
    /// <summary>When a new business day starts: an order before this time belongs to the day before.</summary>
    public TimeOnly BusinessDayCutoff { get; set; } = DefaultBusinessDayCutoff;
    public string? Phone { get; set; }
    public DateOnly? OpenedOn { get; set; }
    /// <summary>The first day the branch counts in like-for-like comparisons. Null: not set.</summary>
    public DateOnly? ComparableFrom { get; set; }
    /// <summary>False: closed for good. Branches are never deleted, because past figures refer to them.</summary>
    public bool IsActive { get; set; } = true;

    public static readonly TimeOnly DefaultBusinessDayCutoff = new(5, 0);
}
