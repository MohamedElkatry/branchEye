# BranchEye Milestones

Target: **v1.0 live on Tue 2 Mar 2027**, less than three months after starting, with one developer.

The work is split by feature. Each feature has a due date and a **Done when** check.
When a feature is done, tick its box. If a due date moves, update it here and add a line under **Changes**.

## Assumptions

- Work weeks run Sunday to Thursday. M1 started Wednesday 9 Dec 2026. That gives 60 working days, and the plan uses all 60.
- **One developer.** Every page already exists in the frontend with mock data (M0). Most of the work is building the backend for each page and connecting the page to it.
- Other team members handle the work that doesn't need code: writing the Arabic text, QA testing, legal pages, the user guide, and talking with the pilot customer.
- From the first database design in M1, each company's data is kept separate.
- **Arabic and English are both in v1.0.** M1 sets up the language switch and right-to-left layout. After that, each page is built in both languages; the developer moves the text into translation files and a team member writes the Arabic.
- **Basic data is entered by hand in v1.0** (M2). Until Foodics and Odoo are connected in M9, pages run on that data plus seed data from a script.
- The permission-check mechanism and its tables are built in M1. Until M7 no permissions are defined, so every check lets the request through. M7 defines the permissions, attaches them to endpoints, and adds the checks in the frontend.
- No automated tests for now. Testing is manual and happens in M11.
- What v1.0 leaves out is listed under **Later (v1.1 and after)**.

## Overview

| # | Milestone | Dates | Days |
|---|-----------|-------|------|
| M0 | Frontend prototype | 17 Nov – 9 Dec 2026 | ✅ done |
| M1 | Infrastructure & login | 9 – 14 Dec 2026 | 4 |
| M2 | Setup & basic data | 15 – 20 Dec 2026 | 4 |
| M3 | Analytics & Operations | 21 – 29 Dec 2026 | 7 |
| M4 | Supply Chain & Inventory | 30 Dec 2026 – 7 Jan 2027 | 7 |
| M5 | Finance & Control | 10 – 13 Jan 2027 | 4 |
| M6 | Alerts | 14 – 18 Jan 2027 | 3 |
| M7 | Roles & permissions | 19 – 25 Jan 2027 | 5 |
| M8 | AI assistant | 26 – 31 Jan 2027 | 4 |
| M9 | POS & ERP integration | 1 – 15 Feb 2027 | 11 |
| | **First working product** | **15 Feb 2027** | |
| M10 | Admin dashboard (internal) | 16 – 17 Feb 2027 | 2 |
| M11 | Testing ∥ production prep | 18 – 28 Feb 2027 | 7 |
| M12 | **v1.0 launch** | **1 – 2 Mar 2027** | 2 |
| — | Later (v1.1 and after) | after v1.0 | |

---

## M1 — Infrastructure & login · 9–14 Dec 2026

The milestone is only four days long because it uses a managed database and login service instead of building those parts.

| ✓ | Feature | Due | Done when |
|---|---------|-----|-----------|
| [ ] | Request Foodics and Odoo API / sandbox access | Wed 9 Dec | Both requests are sent. Access must arrive before M9 starts on 1 Feb |
| [ ] | Choose the backend stack and hosting, with a managed database and authentication service | Wed 9 Dec | The decision is written down, including the country the data must be stored in |
| [ ] | Database and data model: every table has a `company_id`; tables for branches, users, products, sales, stock, purchases and the ledger | Thu 10 Dec | Migrations run |
| [ ] | Environments and CI/CD: dev and production, auto-deploy, a build check on every PR | Thu 10 Dec | A merge to `develop` deploys to dev, and a merge to `main` deploys to production |
| [ ] | Login and authentication: sign in and out, sessions, password reset, invite links | Sun 13 Dec | A user invited by email can set a password and sign in |
| [ ] | Company isolation: every API request is limited to the signed-in user's company | Sun 13 Dec | A user from Company A gets an error when requesting Company B's data |
| [ ] | Permission-check mechanism: tables for permissions, role-permissions and user-branches (per-company roles and each user's one role already exist). Admins pass every check and see every branch. Every endpoint passes through one check (`requirePermission(key)` plus a branch filter). Endpoints with no permission attached are allowed | Sun 13 Dec | Tested: with a test permission on a test endpoint, a user without it gets 403 and a user with it gets through. A user limited to one branch sees only that branch |
| [ ] | Shared services: sending email, scheduled background jobs, audit log | Mon 14 Dec | A scheduled test job writes to the audit log |
| [ ] | Frontend foundations: API data layer, Excel/PDF export component, Arabic/English switch with right-to-left layout | Mon 14 Dec | One page loads from the API, exports, and switches between Arabic and English with the layout mirrored |

## M2 — Setup & basic data · 15–20 Dec 2026

All basic data is entered by hand in v1.0.

| ✓ | Feature | Due | Done when |
|---|---------|-----|-----------|
| [ ] | Company profile and settings: targets, alert thresholds, cost centers, waste reasons | Tue 15 Dec | The Settings page saves to the database |
| [ ] | Users page: invite by email, deactivate | Wed 16 Dec | A company admin adds a user by email, and that user can sign in. Roles come in M7 |
| [ ] | Branches; products and categories; sales channels; payment methods | Thu 17 Dec | Each one can be added, edited and removed |
| [ ] | Suppliers; stock items and units; recipes | Sun 20 Dec | A recipe works out a product's cost from supplier prices |

## M3 — Analytics & Operations · 21–29 Dec 2026

Each page is done when it runs on data from the API, works in Arabic and English, and has its mock data deleted.

| ✓ | Feature | Due | Done when |
|---|---------|-----|-----------|
| [ ] | Seed script: a year of realistic sales for the branches and products entered in M2 (used until M9) | Mon 21 Dec | Running the script fills the demo company with sales |
| [ ] | Sales API (totals by day, hour, channel, payment method and category), Overview and Branches Performance | Tue 22 Dec | The totals match the seed data |
| [ ] | Sales, plus a new Products page opened from **View all** | Wed 23 Dec | Same check as the section header |
| [ ] | Peak Hours and the Branches directory | Thu 24 Dec | Same check as the section header |
| [ ] | Menu Engineering | Sun 27 Dec | Margins use the recipe costs from M2 |
| [ ] | Forecast: a simple statistical baseline for the next 14 days of sales and orders | Mon 28 Dec | The page shows how far the forecast was from actual results |
| [ ] | Insights: rule-based, such as branches under budget, products declining, or unusual days | Tue 29 Dec | Insights are calculated from the data, not hard-coded |

## M4 — Supply Chain & Inventory · 30 Dec 2026 – 7 Jan 2027

Each page is done when it runs on data from the API, works in Arabic and English, and has its mock data deleted.

| ✓ | Feature | Due | Done when |
|---|---------|-----|-----------|
| [ ] | Seed script for stock movements and purchases | Wed 30 Dec | Running the script fills the demo company's stock and purchases |
| [ ] | Inventory | Thu 31 Dec | The page lists stock levels and the items below minimum |
| [ ] | Waste: logging and charts | Sun 3 Jan | Logged waste is saved and appears in the charts |
| [ ] | Purchase Requests: create, approve, reject | Mon 4 Jan | Every status change is saved along with who made it |
| [ ] | Purchase Orders | Tue 5 Jan | An approved request can be turned into an order |
| [ ] | Suppliers & Prices | Wed 6 Jan | A price change updates the recipe costs |
| [ ] | Review the whole section in Arabic and English and fix the gaps | Thu 7 Jan | No untranslated text or broken right-to-left layout remains |

## M5 — Finance & Control · 10–13 Jan 2027

| ✓ | Feature | Due | Done when |
|---|---------|-----|-----------|
| [ ] | Financials (profit and loss), with seed ledger data | Sun 10 Jan | The page runs on data from the API, works in Arabic and English, and has its mock data deleted |
| [ ] | Cost Centers | Mon 11 Jan | Same check |
| [ ] | Budgets | Tue 12 Jan | Budgets are saved in the database instead of the browser's localStorage |
| [ ] | POS vs ERP reconciliation: matching, a likely cause for each difference, settling with a reason | Wed 13 Jan | It works on the seed data. M9 checks it against real data |

## M6 — Alerts · 14–18 Jan 2027

| ✓ | Feature | Due | Done when |
|---|---------|-----|-----------|
| [ ] | Alert engine: a background job checks the thresholds set in Settings | Thu 14 Jan | Crossing a threshold creates an alert |
| [ ] | Alerts page and the bell | Sun 17 Jan | Both show live alerts, and their mock data is deleted |
| [ ] | Resolve an alert, or dismiss it with approval; email for critical alerts | Mon 18 Jan | Every step is saved in the audit log, and critical alerts reach the right people by email. M7 decides who can approve |

## M7 — Roles & permissions · 19–25 Jan 2027

The check mechanism already exists from M1. This milestone defines the permissions and connects them.

| ✓ | Feature | Due | Done when |
|---|---------|-----|-----------|
| [ ] | Permission catalogue: every page and action built in M2–M6 (view, create, edit, approve, export) | Tue 19 Jan | The list is reviewed, agreed and seeded into the permissions table |
| [ ] | Attach a permission to every endpoint using the M1 check | Wed 20 Jan | No endpoint is left without a permission; a test lists any that are |
| [ ] | Frontend checks: hide the pages, buttons and actions a user has no permission for | Thu 21 Jan | A user without a permission doesn't see the page in the sidebar or its buttons |
| [ ] | Default permissions for the default roles (Executive, Finance, Operations, Inventory & Supply, Branch Manager), which every company already gets alongside its protected Admin role | Sun 24 Jan | A new company's default roles come with their permissions |
| [ ] | Roles page (edit the default roles, add new roles, choose their permissions, give each user one role; the Admin role can't be edited) and approvals tied to permissions | Mon 25 Jan | A company can create its own role and give it to a user, and a permission change takes effect on the user's next request |

## M8 — AI assistant · 26–31 Jan 2027

| ✓ | Feature | Due | Done when |
|---|---------|-----|-----------|
| [ ] | Choose the LLM: compare Arabic and English quality, cost per question, where data is processed, and tool calling | Tue 26 Jan | The decision is written down with the test results |
| [ ] | Chat backend: the AI answers by calling our APIs, never the database directly, so it follows the user's permissions and branches | Thu 28 Jan | The AI refuses to give data from branches the user cannot see |
| [ ] | Ask BranchEye AI panel with conversation history and a usage limit for each company | Sun 31 Jan | The canned answers in `App.jsx` are deleted |

## M9 — POS & ERP integration · 1–15 Feb 2027

| ✓ | Feature | Due | Done when |
|---|---------|-----|-----------|
| [ ] | Connector framework: credentials for each company, sync jobs, retries, sync status | Tue 2 Feb | A failed sync is retried and its status shows on screen |
| [ ] | Foodics: branches, products and invoices, with a history import and ongoing sync | Thu 4 Feb | A year of invoices is imported, and new invoices arrive within the sync interval |
| [ ] | Odoo: stock, purchasing, suppliers and prices, product costs, ledger | Wed 10 Feb | Each feed syncs on a schedule |
| [ ] | Match synced records to the ones entered by hand (branches, products, suppliers). Synced records are marked "from POS" or "from ERP" and can't be edited | Thu 11 Feb | No record exists twice, and hand-entered history stays linked |
| [ ] | Check totals against Foodics and Odoo reports, and run the reconciliation on real data | Mon 15 Feb | Totals match for a sample month |

**→ First working product: the whole system works end to end on the dev environment, using real Foodics and Odoo data.**

## M10 — Admin dashboard (internal) · 16–17 Feb 2027

Until this milestone, new companies are created with a script.

| ✓ | Feature | Due | Done when |
|---|---------|-----|-----------|
| [ ] | Platform admin login, kept separate from customer logins; creating a company (name and owner email) and sending the invite | Tue 16 Feb | The owner gets the invite, signs in and adds their users, and a customer account cannot open the admin dashboard |
| [ ] | List of companies with their status (invited, active) | Wed 17 Feb | Every company and its status is visible |

## M11 — Testing ∥ production prep · 18–28 Feb 2027

The team tests while the developer prepares production and fixes the bugs they find. All testing is manual.

| ✓ | Feature | Who | Due | Done when |
|---|---------|-----|-----|-----------|
| [ ] | Production setup: domain, SSL, backups, monitoring, error tracking | Developer | Sun 21 Feb | A backup restores successfully in a test |
| [ ] | Security review: company isolation, permissions, login | Developer | Mon 22 Feb | Company A can never see Company B's data |
| [ ] | Full QA pass on every page in Arabic and English, desktop and mobile | Team | Tue 23 Feb | Every bug found is logged |
| [ ] | Performance check with 50 branches and a year of invoices | Developer | Tue 23 Feb | Pages load in under 2 seconds |
| [ ] | Terms of service, privacy policy, a short user guide, a support channel | Team | Tue 23 Feb | All are published and linked from the app |
| [ ] | Pilot customer acceptance testing (UAT) | Team | Sun 28 Feb | The pilot customer signs off |
| [ ] | Fix the bugs from QA and UAT; go-live checklist and rollback plan | Developer | Sun 28 Feb | No blocker bugs are open, and the checklist is signed off |

## M12 — v1.0 launch · 1–2 Mar 2027

| ✓ | Feature | Due | Done when |
|---|---------|-----|-----------|
| [ ] | Deploy v1.0 to production | Mon 1 Mar | Production runs the tagged `v1.0` release |
| [ ] | Onboard the first customer through the admin dashboard | Tue 2 Mar | The customer's users sign in to production |

After launch, plan a support period of about two weeks to watch for errors and fix them quickly.

## Later (v1.1 and after)

- Retail business type (v1.0 is for restaurants and cafés)
- Excel import for basic data
- Reports page with a custom report builder and scheduled email reports (the page is hidden in v1.0; every page keeps its own export)
- AI-written insights (v1.0 insights are rule-based)
- Alerts: assigning an alert to a person, and a weekly digest
- Sending purchase orders from BranchEye to Odoo
- Tracking AI cost per company
- A staging environment (v1.0 uses dev and production only)
- Plans and billing, with limits for each plan
- Admin dashboard: suspend (force-stop) a company, usage statistics, support access to a company's account
- More advanced AI features
- Automatic periodic retraining of BranchEye's own models. On a schedule (for example weekly), retrain each branch's forecast model on the latest sales and check its accuracy; if the new model does worse, keep the previous one. Any models added later work the same way. The AI assistant's LLM comes from an outside provider, so we can't retrain it. Instead, review it from time to time and switch to a newer version when tests show it does better
- Connectors for more POS and ERP systems
- Automated tests

---

## Schedule risks

- **No spare days:** the plan uses all 60 working days. If something slips, move the AI assistant to v1.1 first; that frees 4 days.
- **M1 and M2 are the tightest milestones.** M1 has to cover the whole infrastructure plus the Arabic/English setup in 4 days. M2 builds six data-entry screens that don't exist in the frontend yet, recipes included, also in 4 days. If M2 slips, take the days from the AI assistant.
- **Arabic:** the frontend has about 760 left/right-specific style classes. They need converting to direction-neutral ones (mostly a mechanical find-and-replace, done in M1). Every page's text also needs moving into translation files.
- **Connecting Foodics and Odoo late:** M3–M8 are built on hand-entered and seed data. Real data can be shaped differently, and any rework comes out of M9's 11 days. Foodics and Odoo access must arrive before 1 Feb.
- **Ramadan (around 8 Feb – 9 Mar):** M9 through M12 fall in Ramadan, when working hours are usually shorter. That includes M9, the hardest milestone. Also check your country's public holidays in February.
- **Eid al-Fitr (around 10 Mar)** falls in the support period right after launch. Plan who is on call.

## Changes

| Date | Change | Reason |
|------|--------|--------|
| 9 Dec 2026 | Plan created | |
| 9 Dec 2026 | Milestones reorganized by feature area | Requested order: infrastructure → reports → alerts → setup → permissions → AI → integrations → admin dashboard → testing → launch. Setup moved up to M2 |
| 9 Dec 2026 | All permission work moved into M7, which grows to 2 weeks. M1 keeps company isolation only. Automated tests removed. Launch moved from 10 Jun to 17 Jun | Permissions are defined from the finished features. No automated tests for now |
| 9 Dec 2026 | Permission-check mechanism and its tables moved into M1; M7 keeps defining permissions, attaching them to endpoints, frontend checks, default roles and the Roles page | Build and test the check once, early; define permissions once the features exist |
| 9 Dec 2026 | Compressed to under 3 months: launch moved from 17 Jun to 4 Mar | Goal is under three months with one developer |
| 9 Dec 2026 | Connections moved back after the AI assistant (M9, 11 days). Arabic/English, hand-entered basic data and the Insights page are back in v1.0. New durations: M1 4, M2 4, M3 7, M4 7, M5 4, M6 3, M7 5, M8 4, M10 2, M11 7, M12 2 days. Launch stays 4 Mar | Team decision |
| 9 Dec 2026 | Recipes kept in v1.0 (M2). Considered and rejected: a simple cost field on each product instead | Product cost must follow supplier prices automatically |
| 9 Dec 2026 | Added automatic periodic model retraining to **Later** | Planned for v1.1 or after |
| 10 Dec 2026 | M1 start moved back from Sun 13 Dec to Wed 9 Dec. Durations are unchanged, so every later date moves two working days earlier. Launch moves from Thu 4 Mar to Tue 2 Mar | Infrastructure and login work actually started on 9 Dec |
| 12 Dec 2026 | Roles belong to each company. Every company has a protected Admin role (every permission, every branch, can't be edited or deleted, at least one admin always) plus editable copies of the default roles. Each user has exactly one role. The owner is contact details on the company, not an access level | Companies need their own roles; an editable admin role could lock a company out |
