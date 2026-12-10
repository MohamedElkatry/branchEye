using System.Net;

namespace BranchEye.Core.Access;

/// <summary>Append-only: the app's database roles may insert but never update or delete.</summary>
public sealed class AuditLogEntry
{
    public long Id { get; set; }
    /// <summary>Null for platform-wide actions.</summary>
    public Guid? CompanyId { get; set; }
    public Guid? UserId { get; set; }
    /// <summary>Set for your team's actions. Foreign key added with platform_admins.</summary>
    public Guid? PlatformAdminId { get; set; }
    /// <summary>sign_in, export, share, role_change, support_access, …</summary>
    public required string Action { get; set; }
    public string? EntityType { get; set; }
    public string? EntityId { get; set; }
    /// <summary>JSON.</summary>
    public string? Details { get; set; }
    public IPAddress? Ip { get; set; }
    public DateTimeOffset CreatedAt { get; set; }
}
