namespace BranchEye.Core.Companies;

public sealed class Branch
{
    public int Id { get; set; }
    public Guid CompanyId { get; set; }
    public required string Code { get; set; }
    public required string Name { get; set; }
    public string? City { get; set; }
    public string? Street { get; set; }
    public TimeOnly? OpensAt { get; set; }
    public TimeOnly? ClosesAt { get; set; }
    public TimeOnly BusinessDayCutoff { get; set; } = new(5, 0);
    public string? Phone { get; set; }
    public DateOnly? OpenedOn { get; set; }
    public DateOnly? ComparableFrom { get; set; }
    public bool IsActive { get; set; } = true;
}
