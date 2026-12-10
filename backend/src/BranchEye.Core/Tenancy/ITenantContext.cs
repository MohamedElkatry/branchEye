namespace BranchEye.Core.Tenancy;

/// <summary>
/// The company the current request or job runs for. The API fills it from the signed-in
/// session and the worker from the job's arguments, never from request input. The data layer
/// passes it to PostgreSQL, whose row-level security returns only that company's rows.
/// </summary>
public interface ITenantContext
{
    Guid? CompanyId { get; }
}

public sealed class TenantContext : ITenantContext
{
    public Guid? CompanyId { get; private set; }

    public void SetCompany(Guid companyId)
    {
        if (companyId == Guid.Empty)
            throw new ArgumentException("A company id is required.", nameof(companyId));
        if (CompanyId is { } current && current != companyId)
            throw new InvalidOperationException("This scope already runs for another company.");
        CompanyId = companyId;
    }
}
