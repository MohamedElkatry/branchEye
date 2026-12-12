namespace BranchEye.Core.Companies;

public sealed class Company
{
    public Guid Id { get; set; }
    public required string Name { get; set; }
    public required string Slug { get; set; }
    public string Country { get; set; } = "SA";
    public string Currency { get; set; } = "SAR";
    public string TimeZone { get; set; } = "Asia/Riyadh";
    public short FiscalYearStartMonth { get; set; } = 1;
    public string? VatNumber { get; set; }
    /// <summary>
    /// Who owns the company, for billing, deletion confirmation, security alerts and support recovery.
    /// Contact details only: they grant no access, and the owner may never sign in.
    /// </summary>
    public string? OwnerName { get; set; }
    public string? OwnerEmail { get; set; }
    public string? OwnerPhone { get; set; }
    public bool IsDemo { get; set; }
    public Guid? CreatedBy { get; set; }
    public DateTimeOffset CreatedAt { get; set; }
    public DateTimeOffset? ClosedAt { get; set; }
}
