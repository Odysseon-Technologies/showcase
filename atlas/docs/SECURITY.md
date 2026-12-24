# Security

What protects ATLAS today, how it was checked, and what is missing. Describes version 0.8.1.

## What must be protected

- Business data of each tenant: sales, stock, supplier prices, plans.
- The rule that only an authorised second person approves a plan.
- Passwords and the session secret.

## Who might cause harm

| Actor | Threat |
|---|---|
| A stranger | Guessing passwords, sending crafted requests or files |
| A user of another tenant | Reading or changing data by guessing ids |
| A user with too little authority | Approving, exporting or changing settings |
| The author of an uploaded file | Formulas that run in a spreadsheet, oversized or broken files |

## Tenant boundary

Every signed-in request finds the membership in the database by the user and tenant in the signed session. The role comes from that record, never from the browser or the token, so removing a membership works at once. Every query is limited to that tenant. A record of another tenant answers 404, the same as one that does not exist.

PostgreSQL enforces the same boundary a second time. The API acts as the role `atlas_app`, which owns nothing. Row-level security shows it only rows of the tenant named in the current transaction, and none at all when no tenant is named. A query that forgets its tenant filter therefore still cannot reach another tenant. `tests/test_rls.py` checks this and fails when a new table has no policy.

What this does not stop: someone who can run their own SQL as `atlas_app` can name any tenant. The policies protect against mistakes in our code, not against a complete takeover of the API.

## Controls

| Area | Control |
|---|---|
| Passwords | scrypt (N = 131072, r = 8), a random salt each, 12 characters or more. A hash made at an older cost is replaced at the next sign-in. An unknown email takes the same work as a wrong password. |
| Two-step sign-in | Six-digit codes of an authenticator app, each accepted once, or one of ten recovery codes. The secret is encrypted with a key that is not in the database. An admin can require it for the whole workspace; until it is set up, a person reaches nothing else. |
| Members | Admins invite, change roles, switch people off and reset passwords. Nobody can do this to their own account. It ends all sessions of that person at once. Links work once, for 72 hours, and only a fingerprint is stored. |
| Guessing | 10 failures for one account, or 50 from one network address, in 15 minutes block further tries for the rest of that time (429). At most 2 password checks run at once, so a flood cannot exhaust memory. |
| Session | Signed (HMAC-SHA-256), 8 hours, in an HttpOnly, SameSite=Strict cookie that is never shown to page scripts; HTTPS only outside dev and test. Signing out or changing the password ends all sessions of that user, also copied ones. |
| Secret | The API refuses to start outside dev and test with the default or a short session secret. |
| Roles | Checked on every route. The web app hides what a role cannot do, but the API decides. |
| Approval | Nobody approves a plan they created or changed, or whose scenario they wrote. Approval and changes lock the same record. An approval names the version that was reviewed and is refused if the plan changed since. |
| Requests | At most 600 a minute from one address. At most 20 use the database at once; others wait in line. Bodies above 64 KB are refused before they are read, except uploads. |
| Uploads | 20 MB limit, CSV and XLSX only, no macros, every row checked. Limits on unpacked size, parts, rows, columns, output, dates and stored errors. XML entities are refused. Only the five newest uncommitted files of a workspace keep their text. |
| Shared resources | At most three active forecasts per workspace. Budget allocation has a work limit and then returns the simpler plan, marked as not proven optimal. |
| Exports | Cells that a spreadsheet would run as a formula are written as text. |
| Database | The API signs in as a restricted role: no table changes, no file access, no change to users' roles. Approvals, exports and audit events can only be added, never changed or deleted. Outside dev and test the API refuses to start as a superuser, as the owner of the tables, or with a default password. Queries use bound parameters. |
| Browser | Content Security Policy that allows only our own files, no inline scripts or styles, no framing. Requests sent by other websites are refused. HTTPS is remembered for a year (HSTS) outside dev and test. API answers are not cached. Fonts come from our own server. |
| Record | Sign-ins, sign-outs, password changes, imports, forecasts, plans, overrides, approvals, exports and settings changes are stored with person and time. Failed sign-ins go to the server log. |
| Container | Runs as a user without privileges, on a read-only disk, without Linux capabilities, with memory and process limits. It does not hold the database owner's password. Ports are reachable from this computer only. |
| Server | HTTPS through Caddy, only ports 80 and 443 open. A backup every day, restored and counted before it is kept. |
| Dependencies | Locked versions. CI fails on a known vulnerability, and Dependabot proposes updates weekly. Licences in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). |

## Known gaps

- Two-step sign-in is off until a person turns it on or an admin requires it.
- An admin can take over any account of their own workspace by resetting its password and second step. The audit trail records it.
- An admin who invites an address can learn from the answer that it already has an account in another workspace. The name of that workspace is not shown.
- Whoever holds an unused link can set the password. Hand links over in a way only that person can read.
- The demo users start with one shared password.
- The sign-in and request limits are kept in memory. A restart clears them. Someone can also block an account on purpose by failing to sign in.
- The database owner can still change audit events. Copy them to a separate system if they must hold as evidence.
- The disk and backups are not encrypted by ATLAS. Use an encrypted disk and store backups safely.
- The container image has not been scanned for known weaknesses.
- No outside security test has been done. The code of version 0.4.0 was reviewed by two AI models of another maker; one critical fault (an invited account without a password could be opened) was found and fixed before release.

ATLAS must not hold real customer data until the owner has agreed terms with that customer and these gaps have been reviewed.

## Reporting a problem

Tell the project owner privately. Do not put customer data or secrets in the report.
