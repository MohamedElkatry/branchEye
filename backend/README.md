# BranchEye backend

ASP.NET Core on .NET 10 (LTS) with PostgreSQL 18. This is Phase 1: the solution, the first tables, and company isolation enforced by PostgreSQL row-level security.

**Database changes: read [MIGRATIONS.md](MIGRATIONS.md).**

## Layout

```
src/BranchEye.Api     HTTP host: /api/auth sign-in, /api/users, /api/company, /api/settings, /api/branches, /api/products, /health, background jobs, Swagger (Development), admin commands
src/BranchEye.Core    domain: companies, branches, users, roles, ITenantContext
src/BranchEye.Data    EF Core DbContext, migrations, tenancy interceptor
db/roles.sql          the three database roles
db/setup-local.sh     creates the roles and the local `brancheye` database
```

## Run locally

You need the .NET 10 SDK and PostgreSQL 18 (Postgres.app is fine) on `localhost:5432`.

```bash
./db/setup-local.sh                                   # once: roles + database
dotnet tool restore
dotnet ef database update --project src/BranchEye.Data
dotnet run --project src/BranchEye.Api                # http://localhost:5080
```

- `GET /health` returns `Healthy` when the API can reach Postgres as `brancheye_app`.
- Swagger is at `/swagger`.
- The React dev server (`npm run dev` in `frontend/`) sends `/api` to the API.

**Postgres.app:** the first time a new program connects, Postgres.app may ask you to allow it. Until you answer, the connection waits and times out after 2 seconds. If `/health` hangs, check for that dialog.

## How company isolation works

| Role | Used by | Row-level security |
|---|---|---|
| `brancheye_owner` | migrations | applies (FORCE), except on `users` (see Sign-in) |
| `brancheye_app` | customer API | applies |
| `brancheye_admin` | admin commands now, admin console later | bypassed; audited |

1. Every customer table has `company_id`, and a `tenant_isolation` policy compares it with `app.current_company_id()`. That function reads the `app.company_id` connection setting.
2. `TenantConnectionInterceptor` sets that value each time EF Core opens a connection, using the scoped `ITenantContext`. When no company is set it clears the value, so every tenant table returns nothing.
3. The company comes from the sign-in cookie, never from the URL or the request body. Each login belongs to exactly one company.
4. Composite foreign keys such as `(company_id, branch_id)` stop a row from pointing at another company's branch or user, even for the admin role.

The local passwords in `db/roles.sql` and `appsettings.Development.json` are for development and CI only.

## Sign-in

Email and password, with ASP.NET Core Identity on the `users` table. The code is in `src/BranchEye.Api/Auth/`.

| Endpoint | What it does |
|---|---|
| `POST /api/auth/login` | `{ email, password }`. Sets the session cookie and returns the user, like `/api/auth/me`. Five wrong passwords lock the account for 2 minutes. |
| `GET /api/auth/me` | The signed-in user, with their company, their one role (`{ id, name, isAdmin }`) and their `permissions` (keys; every key for an admin). 401 when nobody is signed in. |
| `POST /api/auth/logout` | Ends the session. |
| `POST /api/auth/change-password` | `{ currentPassword, newPassword }`. Signs the user out of every other browser. |
| `POST /api/auth/forgot-password` | `{ email }`. Emails a link to set a new password. Always answers 202, so nobody can use it to find out which emails have accounts. |
| `POST /api/auth/reset-password` | `{ email, token, newPassword }`, from that link. Invitations use the same endpoint and kind of token. |

- **Session:** an HttpOnly cookie, `brancheye_session`, encrypted and signed by ASP.NET Core. It holds the user id, the company id and the user's security stamp. It ends when the browser closes or after 12 hours without a request.
- **Company:** on each request, `CompanySession` takes the company from the cookie, sets it as the request's `TenantContext` and reloads the user. Changing or resetting the password changes the security stamp, which ends the user's sessions in every other browser.
- **Before sign-in** the company is unknown, so row-level security hides every user. The `app.find_login_company(email)` function (migration `LoginLookup`) is the one way across companies: for an email, it returns only the company id. It runs as `brancheye_owner`, so `users` doesn't force row-level security on its owner any more. `brancheye_app` is still filtered.
- **Passwords:** at least 10 characters. Links in emails work for 3 days, once.
- **Temporary passwords:** a user with `must_change_password` can only change their password. Put customer endpoints in the `app.MapBranchEyeApi()` group (`Auth/ApiGroup.cs`), which enforces this. The `/api/auth` endpoints are a separate group (`app.MapGroup("/api/auth")`), so the check skips them; don't move them into `MapBranchEyeApi()`, or a user with a temporary password could never change it.
- **Emails** go through SMTP once it is set up (see Email). Password-reset emails are sent by a background job, so the answer is as quick for an unknown email as for a real one.
- Every sign-in, sign-out, password change and password reset adds a row to `audit_log`.

### Create a company and sign in

Until the admin dashboard (M10), your team creates companies from the command line. These commands connect as `brancheye_admin` (`ConnectionStrings:Admin`):

```bash
dotnet run --project src/BranchEye.Api -- create-company --name "Demo Group" --slug demo --owner-email you@example.com --owner-name "Your Name"
```

```bash
dotnet run --project src/BranchEye.Api -- invite-user --company demo --email someone@example.com --name "Someone" --role "Finance"
```

`create-company` also creates the company's default settings (see Settings), its starting sales channels and payment methods (see Branches and products), and its roles: its Company Admin role and the default roles (Executive, Finance, Operations, Inventory & Supply, Branch Manager). The owner is recorded as the company's contact (add `--owner-phone` to record a phone number) and becomes its first Company Admin. To make someone else the first admin, add `--admin-email` and `--admin-name`, both or neither; the owner then stays a contact only, with no login. Every user has exactly one role: give `invite-user` either `--role "<name>"` or `--admin`. In Development, each command prints an invitation email with a link: `<Auth:AppBaseUrl>/accept-invitation?email=…&token=…`.

With the API and the web app (`npm run dev` in `frontend/`) running, open that link, set the password, and sign in.

### What the web app needs

- Call `/api/*` on the app's own origin (the Vite dev server forwards them to the API), so the browser keeps the cookie. Send JSON.
- On load, `GET /api/auth/me`. A 401 means nobody is signed in: show the sign-in page.
- When `mustChangePassword` is true, show only a change-password page (`POST /api/auth/change-password`). Every other `/api` endpoint answers 403 until then.
- An `/accept-invitation` page for invitation links and a `/set-password` page for reset links. Both read `email` and `token` from the address and send them with the new password to `POST /api/auth/reset-password`.
- Errors come as `{ "error": code, "message": text, "details": [...] }`. The codes: `invalid_request`, `invalid_credentials`, `locked_out`, `two_factor_unsupported`, `not_signed_in`, `wrong_password`, `password_rejected`, `invalid_link`, `password_change_required`, `forbidden`. The Users endpoints add their own (see Users).
- Use `permissions` from `/api/auth/me` to hide pages and buttons the user can't use. The API still checks every request.

## Roles and permissions

- **Roles** belong to a company, and every user has exactly one (`users.role_id`). Each company has one **Admin** role (`is_admin`): every permission and every branch. The database refuses to change or delete it, or to turn another role into it. The other roles start as copies of the defaults (`Role.CreateDefaults`) and are the company's to edit.
- **Permissions** are a product-wide catalog, `app.permissions`, seeded from `Permissions.All` in `src/BranchEye.Core/Access/Permission.cs`, so a new permission needs a migration. `admin_only` permissions (`users.manage`, `roles.manage`, `company.manage`) belong to the Admin role alone. `app.role_permissions` holds what each company gives its other roles; the database refuses rows for the Admin role or for admin-only permissions.
- **The check:** mark an endpoint in `app.MapBranchEyeApi()` with `.RequirePermission(Permissions.X)`. The group's one filter (`Access/RequirePermission.cs`) answers 403 `forbidden` when the user lacks it. An endpoint with no permission is open to every signed-in user.
- **The branch filter:** get the user's `UserAccess` from `AccessService` and filter branch data in the query with `.VisibleTo(access)` (branches) or `.InBranchesOf(access)` (rows that implement `IBranchScoped`). Admins and users with `all_branches` see every branch; anyone else sees the branches in `user_branch_scope`.

## Users

The Users page's API, in `src/BranchEye.Api/Users/`. Every endpoint needs `users.manage`, which only the Admin role has.

| Endpoint | What it does |
|---|---|
| `GET /api/users` | Every user of the company, by name. |
| `POST /api/users` | Invites a user: `{ email, fullName, jobTitle, roleId, allBranches, branchIds }`. Answers 201 and emails the invitation link from a background job. |
| `PUT /api/users/{id}` | Replaces `{ fullName, jobTitle, roleId, allBranches, branchIds }`. The email can't be changed. |
| `POST /api/users/{id}/resend-invitation` | Emails a new link to a user who hasn't chosen a password yet. |
| `POST /api/users/{id}/deactivate` | Stops the user signing in, and ends their sessions and emailed links. |
| `POST /api/users/{id}/reactivate` | Lets them sign in again with their old password. Someone who never chose one needs a new invitation. |
| `GET /api/roles` | The company's roles to choose from: `{ id, name, isAdmin }`. |

- **A user** comes back as `{ id, email, fullName, jobTitle, role: { id, name, isAdmin }, allBranches, branchIds, status, lastActiveAt, createdAt }`. `status` is `invited`, `active` or `deactivated`.
- **Branches:** send `allBranches: true`, or at least one id in `branchIds`. The Admin role always sees every branch, so both are ignored for it.
- **Admins** can't deactivate themselves or change their own role, and a company always keeps at least one active admin.
- **Deactivated users** are kept, because the audit log refers to them. Signing in answers `invalid_credentials`, as if the account didn't exist. Their email stays taken.
- **Error codes:** `invalid_request` (400), `user_not_found` (404), and with 409: `email_taken`, `own_account`, `last_admin`, `not_invited`, `changed_meanwhile`.
- Every change adds a row to `audit_log`, with the admin as the user and the changed user as the entity.

## Company profile

In `src/BranchEye.Api/Companies/`. Both endpoints need `company.manage`, which only the Admin role has.

| Endpoint | What it does |
|---|---|
| `GET /api/company` | `{ name, vatNumber, ownerName, ownerEmail, ownerPhone, fiscalYearStartMonth, country, currency, timeZone }` |
| `PUT /api/company` | Replaces everything except `country`, `currency` and `timeZone`, which are read-only. Returns the saved profile. |

- **Required:** `name`, `ownerName`, `ownerEmail` and `fiscalYearStartMonth` (1 to 12). An empty `vatNumber` or `ownerPhone` clears it.
- **VAT number:** for a company in Saudi Arabia, 15 digits that start and end with 3.
- **The owner** is contact details only. Changing them doesn't change who can sign in.
- A field that can't be saved answers 400 `invalid_request`, with the reason in `message`. Each change adds a `company_update` row to `audit_log` with the old and new values.

## Settings

Targets, alert limits, cost centers and waste reasons, in `src/BranchEye.Api/Settings/`. Every signed-in user can read them, because the pages need them; M7 decides who keeps that. Changing them needs `company.manage`, which only the Admin role has.

| Endpoint | What it does |
|---|---|
| `GET /api/settings` | `{ targets: { foodCostPercent, wastePercent, expensesPercent }, alerts: { foodCostPercent, wastePercent, forecastGapPercent, stockCoverDays, reconciliationVariance, syncGapMinutes } }` |
| `PUT /api/settings` | Replaces all of them, in the same shape. Returns what was saved. |
| `GET /api/cost-centers`, `GET /api/waste-reasons` | The company's list by name: `{ id, name, isActive }`, including entries that are turned off. |
| `POST /api/cost-centers`, `POST /api/waste-reasons` | Adds an entry: `{ name }`. Answers 201. |
| `PUT /api/cost-centers/{id}`, `PUT /api/waste-reasons/{id}` | Replaces `{ name, isActive }`. |

- **Targets** are percentages of net sales. `null` means no target, which is how a new company starts. Monthly sales targets per branch are budgets (M5), not settings.
- **Alerts** are the limits the alert engine (M6) will check; nothing reads them yet. `null` or a missing value turns that alert off. A new company starts with food cost above 31%, waste above 5%, sales more than 10% from the forecast, stock under 2 days, a POS and ERP difference above 500 a day, and 60 minutes without POS sales.
- **Values** must be more than 0, and percentages at most 100. They are rounded to two decimals.
- **Lists:** entries are turned off with `isActive: false`, never deleted, because past records refer to them. Offer only active ones for new records. Names are unique in the list, ignoring case, including entries that are turned off.
- **Error codes:** `invalid_request` (400), `cost_center_not_found` and `waste_reason_not_found` (404), `name_taken` (409).
- Each change adds a row to `audit_log`: `settings_update`, `cost_center_create`, `cost_center_update`, `waste_reason_create` or `waste_reason_update`.

## Branches and products

The basic data entered by hand in v1.0, in `src/BranchEye.Api/Branches/`, `Products/` and `Settings/CompanyListEndpoints.cs`. Every signed-in user can read it, except that `GET /api/branches` returns only the branches the user can see; M7 decides who keeps that. Changing it needs `company.manage`, which only the Admin role has.

| Endpoint | What it does |
|---|---|
| `GET /api/branches` | The branches the user can see, by name: `{ id, code, name, city, street, phone, opensAt, closesAt, businessDayCutoff, openedOn, comparableFrom, isActive }`. |
| `POST /api/branches` | Adds a branch: the same fields without `id` and `isActive`. Answers 201. |
| `PUT /api/branches/{id}` | Replaces every field, `isActive` included. |
| `GET /api/products` | The company's products by name: `{ id, name, categoryId, price, isActive }`. |
| `POST /api/products` | Adds a product: `{ name, categoryId, price }`. Answers 201. |
| `PUT /api/products/{id}` | Replaces `{ name, categoryId, price, isActive }`. |
| `/api/product-categories`, `/api/sales-channels`, `/api/payment-methods` | Lists that work like `/api/cost-centers` (see Settings). |

- **Removing:** send `isActive: false`. Nothing is deleted, because past sales refer to it. The lists include what is turned off; offer only active entries for new records.
- **Branch codes** are up to 20 letters, digits, `-` or `_`, saved in upper case and unique in the company. Only `code` and `name` are required.
- **Hours:** send times as `HH:mm`, both or neither; they come back as `HH:mm:ss`. A closing time earlier than the opening time means after midnight. For a branch open 24 hours, leave both empty.
- **`businessDayCutoff`** is when a new business day starts: an order before it belongs to the day before. Empty means 05:00. It has to fall while the branch is closed.
- **`comparableFrom`** is the first day the branch counts in like-for-like comparisons.
- **Prices** are before VAT, from 0, rounded to two decimals. A product's cost will come from its recipe. Product names are unique in the company, ignoring case, so each size is its own product, such as "Latte (Large)".
- **Categories:** a product can only be put in an active category. It stays in its category if that is turned off later.
- **A new company starts with** the channels Dine-in, Takeaway, Delivery and Delivery Apps, and the payment methods Mada, Visa / Mastercard, Cash, Apple Pay and STC Pay. It has no categories.
- **Error codes:** `invalid_request` (400); `branch_not_found`, `product_not_found`, `product_category_not_found`, `sales_channel_not_found` and `payment_method_not_found` (404); `code_taken` and `name_taken` (409).
- Each change adds a row to `audit_log`, such as `branch_create` or `product_update`.

## Email

With `Email:Smtp:Host` set, the API and the admin commands send real email through that server, in any environment. Without it, Development writes each email to the console so you can open the links, and other environments log an error and send nothing. The code is in `src/BranchEye.Api/Email/`.

| Setting (`Email:Smtp:…`) | Value |
|---|---|
| `Host` | Such as `smtp.gmail.com` |
| `Port` | `587` (default) or `465`. The connection always uses TLS, except to a server on your own machine. |
| `Username`, `Password` | The mail account. For Gmail, the address and an app password without its spaces. |
| `FromAddress`, `FromName` | Who emails come from. For Gmail, the same address as `Username`. |
| `AllowedRecipients` | For test environments: the only addresses (`a@example.com`) or domains (`@example.com`) that get email. Empty means everyone. |

**Never put the password in `appsettings*.json`.** On a server, use environment variables with `__` between the parts: `Email__Smtp__Password`, `Email__Smtp__AllowedRecipients__0`. On your machine (Development only), use user secrets, which are stored outside the repository:

```bash
dotnet user-secrets --project src/BranchEye.Api set "Email:Smtp:Host" "smtp.gmail.com"
```

Set the others the same way. To go back to console emails: `dotnet user-secrets --project src/BranchEye.Api clear`.

## Background jobs

[Hangfire](https://www.hangfire.io) runs scheduled work inside the API, so there is no extra service to deploy. The code is in `src/BranchEye.Api/Jobs/`.

- **Database:** the `BackgroundJobs` migration creates the `hangfire` schema, and Hangfire creates its own tables there when the API starts. Apply the migration before starting the API.
- **One run per company:** on schedule, `CompanyJobRunner` queues the job once for each open company. Each run sets that company as its `TenantContext`, so row-level security applies as it does to a request. The list of companies comes from `app.open_company_ids()`, which returns only ids.
- **Failures:** a failed run is retried up to 3 times, without affecting other companies. If a company's previous run of the same job hasn't finished, the new one is skipped.
- **Schedules** are cron expressions in UTC, in `Jobs:Schedules`. A job with no schedule there doesn't run.
- **Dashboard:** <http://localhost:5080/hangfire>, in Development only.
- **Test job:** `audit-test` adds a `job_test` row to each company's `audit_log` every 5 minutes. It is scheduled in Development only.

To add a job, implement `ICompanyJob`, add its name and registration in `JobsSetup.cs`, and give it a schedule. A run can be retried, so running it twice must be safe.
