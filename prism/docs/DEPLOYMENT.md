# Running PRISM somewhere else

**PRISM runs only on the owner's computer today. Nothing is deployed, and nothing below has been bought or switched on.** This is the plan for a pilot with one client, to be done only after an agreement and a security review.

## What has to run

| Part | Needs |
|---|---|
| Web server (`uvicorn app.main:app`) | One process. The limit on failed sign-ins is kept in its memory |
| Worker (`python -m app.worker`) | One process. Reads one document at a time, and OCR uses every processor core |
| PostgreSQL 16 or newer | Two users: the owner for updates, a limited one for the application |
| A private folder for files | On an encrypted disk, never inside a public web folder |

A sensible start is one small server with 4 processor cores and 8 GB of memory. That is an estimate from a laptop, not a load test.

## Before real documents

1. A signed agreement on what may be stored, where and for how long.
2. HTTPS in front, and `PRISM_SECURE_COOKIES=true`.
3. `PRISM_ENV=production`. It hides the demo accounts and blocks demo loading.
4. Real accounts. There is no sign-up, password reset or two-step sign-in yet, so add an identity provider.
5. The reading process in a container without network access, and a virus scanner.
6. Disk encryption for the database and the files.
7. Daily backups to another machine, and a restore that has been tried.
8. `retention_days` agreed with the client, and `prism cleanup --yes` run on a schedule.
9. Their own documents measured, with their permission, before anyone relies on the results.

## Backup and restore

```powershell
.\prism backup
```

This saves the database and all files in a dated folder in `~/.prism-dev/backups`, with checksums. A backup holds everything PRISM knows and is not encrypted, so store it accordingly.

To put one back, stop PRISM first. This replaces everything PRISM holds. It saves the current state before that, keeps the old files in a folder beside the new ones, and refuses a damaged backup.

```powershell
.\prism restore C:\path\to\backup --yes
```

Tried on 24 December 2026 in a separate copy: history deleted, names changed and all files removed. After the restore, the counts of documents, values, history entries and files were as before, and the application still could not edit the history.

## Updating

Stop PRISM, make a backup, get the new version, run `.\prism bootstrap`, and start it again. Database changes are applied in order and can be undone one by one.

## A public demo

Only with the founders' approval: made-up data only, a workspace for each visitor, upload limits and a regular reset.
