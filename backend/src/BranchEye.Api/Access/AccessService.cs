using BranchEye.Core.Access;
using BranchEye.Data;
using Microsoft.EntityFrameworkCore;

namespace BranchEye.Api.Access;

/// <summary>
/// Works out what the signed-in user may do and see, once per request: the permission check and the
/// branch filter both read the same <see cref="UserAccess"/>.
/// </summary>
public sealed class AccessService(BranchEyeDbContext db)
{
    private UserAccess? _access;

    public async Task<UserAccess> GetAsync(AppUser user, CancellationToken cancellationToken)
    {
        if (_access is not null)
            return _access;

        // Row-level security already limits these to the user's company; the company filters
        // are kept so the queries mean the same thing for any database account.
        var isAdmin = await db.Roles
            .Where(r => r.CompanyId == user.CompanyId && r.Id == user.RoleId)
            .Select(r => r.IsAdmin)
            .SingleAsync(cancellationToken);

        var permissionKeys = isAdmin
            ? Permissions.All.Select(p => p.Key).ToHashSet()
            : (await db.RolePermissions
                .Where(rp => rp.CompanyId == user.CompanyId && rp.RoleId == user.RoleId)
                .Select(rp => rp.PermissionKey)
                .ToListAsync(cancellationToken)).ToHashSet();

        var branchIds = isAdmin || user.AllBranches
            ? []
            : await db.UserBranchScopes
                .Where(s => s.CompanyId == user.CompanyId && s.UserId == user.Id)
                .Select(s => s.BranchId)
                .ToArrayAsync(cancellationToken);

        return _access = new UserAccess
        {
            IsAdmin = isAdmin,
            PermissionKeys = permissionKeys,
            AllBranches = user.AllBranches,
            BranchIds = branchIds,
        };
    }
}
