# Database migrations: how they work in BranchEye

## 1. What a migration is

A migration is one step that changes the database's **structure**: create a table, add a column, add an index, add a security rule. Think of it as a git commit for the database:

- Each migration is a C# file in `src/BranchEye.Data/Migrations/`, with an `Up()` method (apply the change) and a `Down()` method (undo it).
- Migrations run **in order**, by the timestamp at the start of their file name.
- The database records which migrations it already has, in the table `public.__ef_migrations_history`. Running "update" applies only the ones it hasn't seen yet.

So every developer's laptop, the test databases, CI and production all end up with exactly the same structure, built by the same steps.

You **don't write most migrations by hand.** You change the C# classes, and EF Core (Entity Framework Core, the database library) compares them with what the database had last time and writes the migration for you.

## 2. The pieces in this project

| Piece | Where | What it is |
|---|---|---|
| Entity classes | `src/BranchEye.Core/Companies/`, `Access/` | Plain C# classes such as `Company` and `Branch`. One class is one table; one property is one column. |
| Configurations | `src/BranchEye.Data/Configurations/` | Details the classes can't express: table names, keys, indexes, foreign keys, CHECK rules, default values. |
| DbContext | `src/BranchEye.Data/BranchEyeDbContext.cs` | The list of tables (`DbSet<...>`) EF Core knows about. |
| Migration files | `src/BranchEye.Data/Migrations/` | `<timestamp>_<Name>.cs` is the change itself; read and review it. `<timestamp>_<Name>.Designer.cs` is generated, so don't touch it. |
| Model snapshot | `Migrations/BranchEyeDbContextModelSnapshot.cs` | EF's picture of "the model as of the latest migration". `migrations add` compares your classes with it to work out what changed. Never edit it by hand. |
| History table | `public.__ef_migrations_history` in the database | Which migrations this database already has. |
| The `dotnet ef` tool | `.config/dotnet-tools.json` | The command-line tool, pinned to version 10.0.16 for everyone. Run `dotnet tool restore` once per machine. |
| Connection | `DesignTimeDbContextFactory` in `src/BranchEye.Data/BranchEyeDb.cs` | Where `dotnet ef` connects. Default: your local `brancheye` database as `brancheye_owner`. Override it with the `BRANCHEYE_MIGRATIONS_CONNECTION` environment variable. |

**Migrations always run as `brancheye_owner`.** The API's account, `brancheye_app`, can read and write data but can't change the structure.

The migrations so far:

1. `InitialSchema`: the tables `companies`, `branches`, `users`, `roles` (seeded with the six roles), `user_roles`, `user_tokens`, `user_branch_scope` and `audit_log`.
2. `TenantSecurity`: hand-written SQL. It adds the row-level security rules that keep each company's rows separate, and the permissions for the three accounts.

## 3. Your first run (do this now)

Run every command from the `backend/` folder.

Your local `brancheye` database was built from an earlier copy of these migrations, with different timestamps. If you simply ran "update", EF would try to create tables that already exist. Start it fresh: it holds no real data.

```bash
cd backend
dotnet tool restore                                          # installs dotnet-ef 10.0.16 for this repo
dotnet ef database drop --force --project src/BranchEye.Data # deletes the local brancheye database
./db/setup-local.sh                                          # recreates the 3 roles (if missing) and an empty brancheye
dotnet ef database update --project src/BranchEye.Data       # applies all migrations
```

Check it worked:

```bash
dotnet ef migrations list --project src/BranchEye.Data   # every migration, with "(Pending)" on any not applied yet
```

Or look inside the database (Postgres.app's `psql`):

```bash
/Applications/Postgres.app/Contents/Versions/latest/bin/psql -d brancheye -c '\dt app.*'
```

## 4. Everyday workflow: changing the database

Example: add a `phone` column to `companies`.

**Step 1: change the model.** Add the property in `src/BranchEye.Core/Companies/Company.cs`:

```csharp
public string? Phone { get; set; }
```

`string?` means the column allows empty values (nullable); `string` means it's required. Anything that isn't automatic goes in the matching configuration class, such as a maximum length, an index or a default value.

**Step 2: create the migration.** Give it a name that says what changes:

```bash
dotnet ef migrations add AddCompanyPhone --project src/BranchEye.Data
```

This writes the migration files and updates the snapshot. **It doesn't touch the database.**

**Step 3: review the generated file**, `Migrations/<timestamp>_AddCompanyPhone.cs`. You should see roughly this:

```csharp
migrationBuilder.AddColumn<string>(name: "phone", schema: "app", table: "companies", type: "text", nullable: true);
```

Read every migration before applying it. See section 6 for what to look for.

**Step 4: apply it to your database.**

```bash
dotnet ef database update --project src/BranchEye.Data
```

**Step 5: build and commit.** Run `dotnet build`. Then commit the entity change, the configuration change, **both** new migration files and the updated snapshot together, in one commit.

When a teammate pulls your commit, they run `dotnet ef database update` and get the same change.

## 5. Command cheat sheet

Run all of these from `backend/`, and add `--project src/BranchEye.Data` to each one.

| Command | What it does | Touches the database? |
|---|---|---|
| `dotnet ef migrations add <Name>` | Creates a migration from your model changes | No |
| `dotnet ef migrations list` | Lists migrations and which are pending | Reads only |
| `dotnet ef database update` | Applies all pending migrations | **Yes** |
| `dotnet ef database update <Name>` | Moves the database to exactly that migration, running `Down()` if it's older | **Yes** |
| `dotnet ef database update 0` | Undoes every migration (empty database) | **Yes** |
| `dotnet ef migrations remove` | Deletes the **latest** migration's files, only if it hasn't been applied | No (checks only) |
| `dotnet ef migrations script` | Prints the SQL for all migrations without running it | No |
| `dotnet ef migrations script --idempotent -o migrate.sql` | SQL file that's safe to run on a database at any version | No |
| `dotnet ef migrations has-pending-model-changes` | Fails if you changed the model but forgot `migrations add` | No |
| `dotnet ef database drop --force` | Deletes the whole database | **Yes, everything** |

To run against a different database, set the connection for one command:

```bash
BRANCHEYE_MIGRATIONS_CONNECTION="Host=...;Database=...;Username=brancheye_owner;Password=..." \
  dotnet ef database update --project src/BranchEye.Data
```

## 6. Reviewing a migration: what to check

EF guesses what you meant. Usually it's right; these are the cases where it isn't:

- **Renames become drop + add, and the data is lost.** If you rename a property, EF may write `DropColumn` and `AddColumn`, which wipes the column's data. Replace them with `migrationBuilder.RenameColumn(...)`. The same goes for renaming a table (`RenameTable`).
- **A new required column on a table that already has rows.** `nullable: false` with no default fails when existing rows have no value. Either add a default (`defaultValue:` or `defaultValueSql:`), or add it as nullable, fill it, then make it required in a second migration.
- **Data changes.** Migrations change structure, but you can also move data with `migrationBuilder.Sql("UPDATE ...")` in the same migration.
- **Anything you didn't expect.** If a table or column you didn't touch appears in the migration, stop. Someone else's change may be missing from your snapshot (see section 9).
- **`Down()` must undo `Up()`.** Generated ones do; check any you write by hand.

## 7. BranchEye rule: every company table needs row-level security

Every table holding one company's data has a `company_id` column. PostgreSQL itself then makes sure the API only ever sees the signed-in company's rows. EF Core can't generate that part, so **every migration that adds a company table needs a few lines of hand-written SQL**. Nothing checks this automatically, so don't forget it.

For a new table `app.alerts`: after `migrations add`, add this to the end of `Up()`:

```csharp
migrationBuilder.Sql("""
    ALTER TABLE app.alerts ENABLE ROW LEVEL SECURITY;
    ALTER TABLE app.alerts FORCE ROW LEVEL SECURITY;
    CREATE POLICY tenant_isolation ON app.alerts
        USING (company_id = app.current_company_id())
        WITH CHECK (company_id = app.current_company_id());

    GRANT SELECT, INSERT, UPDATE ON app.alerts TO brancheye_app;
    GRANT SELECT, INSERT, UPDATE, DELETE ON app.alerts TO brancheye_admin;
    """);
```

and this to the **start** of `Down()`, before EF's `DropTable`:

```csharp
migrationBuilder.Sql("DROP POLICY IF EXISTS tenant_isolation ON app.alerts;");
```

Grant `brancheye_app` only what the API really needs. The audit log, for example, gets `SELECT, INSERT` and never `UPDATE` or `DELETE`. Also add `GRANT USAGE ON ALL SEQUENCES IN SCHEMA app TO brancheye_app;` if the new table has an auto-numbered id.

`TenantSecurity.cs` is the full example.

## 8. Undoing a mistake

| Situation | What to do |
|---|---|
| Created a migration, **not applied** yet | `dotnet ef migrations remove`, fix the model, `migrations add` again |
| Applied it to **your own** database, **not pushed** | `dotnet ef database update <PreviousMigrationName>` (runs `Down()`), then `dotnet ef migrations remove` |
| Already **pushed**, or applied anywhere else | **Never edit or delete it.** Others may already have it. Write a **new** migration that fixes things. |
| Your local database is in a mess | `dotnet ef database drop --force`, `./db/setup-local.sh`, `dotnet ef database update`. This is fine locally, never on a shared server. |

## 9. Working in a team

- **After every `git pull`, run `dotnet ef database update`.** `migrations list` shows anything pending.
- **Never change a migration that's on `main`.** Fix forward with a new one.
- **One migration per change, named after the change:** `AddCompanyPhone`, `CreateAlerts`.
- **When two people add migrations at the same time**, git usually reports a conflict in `BranchEyeDbContextModelSnapshot.cs`. Don't hand-merge it. Instead, keep `main`'s version of the migrations and snapshot, run `dotnet ef database update <the migration before yours>` and `dotnet ef migrations remove` to drop yours, merge `main`, then run `migrations add` again. Your migration then comes after theirs.
- **CI checks** that nobody changed the model without a migration (`has-pending-model-changes`).

## 10. CI

- In GitHub, the **Backend** workflow builds the solution and runs `has-pending-model-changes` for every push that changes `backend/`. It doesn't apply the migrations to a database.

## 11. Real servers (later)

Production isn't set up yet. When it is:

1. Create the three roles once, with real passwords instead of the `_dev` ones in `db/roles.sql`, and an empty database owned by `brancheye_owner`.
2. For each release, generate the SQL so it can be reviewed and kept with the release:
   ```bash
   dotnet ef migrations script --idempotent -o migrate.sql --project src/BranchEye.Data
   ```
3. Run it as `brancheye_owner` **before** starting the new API version, with a backup taken first. Later we can automate this step in the deployment pipeline.

## 12. Troubleshooting

| Error | Cause and fix |
|---|---|
| `relation "..." already exists` | The database already has tables that the history table doesn't know about, for example after migrations were regenerated. Locally: drop and recreate (section 3). |
| `role "brancheye_owner" does not exist` or `password authentication failed` | The roles are missing. Run `./db/setup-local.sh`. |
| `database "brancheye" does not exist` | Run `./db/setup-local.sh`. |
| `permission denied for ...` | You're connected as the wrong account, or a new table is missing its `GRANT` (section 7). |
| Hangs for 15 seconds, then a timeout | Postgres.app is waiting for you to allow the program in a dialog. Look for it, allow it, and run the command again. |
| `Could not execute because the specified command or file was not found` | Run `dotnet tool restore` first. |
| `You must install or update .NET to run this application` | The `dotnet` in your terminal has no .NET 10 runtime. Check with `dotnet --list-runtimes`; you need `Microsoft.NETCore.App 10.x`. |
| `No project was found` | Run from `backend/` and include `--project src/BranchEye.Data`. |
| `Build failed.` | `dotnet ef` builds the code first. Run `dotnet build` to see the errors. |
| `The model ... has pending changes` | You changed an entity or configuration without running `migrations add`. |
| The warnings `IdentityUserClaim was first mapped explicitly and then ignored` | Expected: we deliberately don't use those two Identity tables. Ignore them. |
