# Deployment

ATLAS has not been deployed publicly. This page covers running the finished product as one container, and what a public server would still need.

## On your own computer

```
docker compose --profile app up -d --build --wait
```

This builds the web app and the API into one image, starts PostgreSQL, applies the migrations and serves everything on http://localhost:8000. Load the demo data and users from the host:

```
uv run scripts/atlas.py bootstrap
uv run scripts/atlas.py seed
uv run scripts/atlas.py users
```

Stop it with `docker compose --profile app down`. The data stays in the `atlas-pg` volume.

## On a server

You need a Linux server with Docker, a domain that points to it, and open ports 80 and 443. ATLAS has been run this way on one computer with a test certificate, never on a public server.

1. Put these in a file named `.env` next to `compose.yaml`, readable by you only. Make each secret with `openssl rand -hex 32`, and never use one twice.

   ```
   ATLAS_DOMAIN=atlas.example.com
   ATLAS_DB_PASSWORD=...
   ATLAS_APP_DB_PASSWORD=...
   ATLAS_SESSION_SECRET=...
   ATLAS_DATA_KEY=...
   ```

2. Start everything. Caddy fetches the HTTPS certificate by itself.

   ```
   docker compose -f compose.yaml -f compose.server.yaml --profile app up -d --build --wait
   ```

3. Create the first workspace. The command prints a link that works once, for 72 hours; put `https://` and your domain in front of it.

   ```
   docker compose -f compose.yaml -f compose.server.yaml --profile app run --rm migrate \
     python scripts/workspace.py create acme "Acme Foods" anna@acme.example --currency INR
   ```

   `workspace.py rescue acme anna@acme.example` lets an admin in again who lost both the password and the second step.

4. Sign in, turn on two-step sign-in under Settings, require it for everybody, and invite the others there.

**Keep a copy of `ATLAS_DATA_KEY` in a password manager, apart from the backups.** Without it, everybody who uses two-step sign-in has to be reset.

Optional: `ATLAS_BACKUP_DIR` (default `./backups`), `ATLAS_BACKUP_KEEP` (default 14 dumps), `ATLAS_METRICS_TOKEN`, `ATLAS_REQUESTS_PER_MINUTE` (default 600 for one address; 0 turns the limit off).

The settings of the API itself, for a setup without these Compose files:

| Name | Value |
|---|---|
| `ATLAS_ENV` | `demo`, `staging` or `prod`. The session cookie is then sent over HTTPS only. |
| `ATLAS_SESSION_SECRET` | Random, 32 characters or more. The API refuses to start without it. |
| `ATLAS_DATA_KEY` | Random, 32 characters or more, different from the session secret. Encrypts the secrets of two-step sign-in. |
| `ATLAS_DATABASE_URL` | For the API: `postgresql+psycopg://atlas_app:password@host/database` |
| `ATLAS_OWNER_DATABASE_URL` | The database owner, for migrations and scripts only. **Never give it to the API.** |
| `ATLAS_APP_DB_PASSWORD` | The password that `scripts/db_role.py` gives to `atlas_app`; 16 characters or more |

In the passwords use letters, digits, `-` and `_` only, because Compose puts them into an address. The owner password is read when the database volume is first created. A changed one needs `ALTER ROLE atlas PASSWORD` in the database.

Rules that keep it correct and safe:

1. **Run exactly one API process.** The job queue and the sign-in limit live in its memory. A second process would run jobs twice and weaken the limit.
2. **Put an HTTPS proxy in front** and do not expose port 8000. The overlay does this with Caddy. With another proxy, set `FORWARDED_ALLOW_IPS` to the address of the proxy as the API sees it; otherwise all visitors share one address and one sign-in limit.
3. **Set every password and secret yourself.** The defaults in `compose.yaml` are public; the API refuses them outside dev and test.
4. **Migrate before starting a new version:** `alembic upgrade head`, then `python scripts/db_role.py`, both with the owner URL. Take a backup first.
5. **Use demo accounts only** for a public demo, and reset the data regularly.

## Health and logs

`GET /api/v1/ready` answers when the process is up and the database can be reached; the health check of the image uses it. `GET /api/v1/health` tests the process only. Logs go to standard output. Every answer carries an `X-Request-ID`; an unexpected error shows that number to the person and writes the cause to the log under the same number. Every import, forecast, plan, override, approval, export and settings change is recorded in the `audit_event` table with the person and the time.

With `ATLAS_METRICS_TOKEN` set (32 characters or more), `GET /api/v1/metrics` gives the number of requests, errors and response times in the Prometheus format to a caller with `Authorization: Bearer <token>`. Caddy does not pass it on, so read it from inside the server.

Watch two things from outside: `https://<domain>/api/v1/ready`, and that `docker ps` shows the `backup` container as healthy. It turns unhealthy when the last good backup is older than 26 hours. No alert is sent by ATLAS itself.

A restart marks a running forecast as failed with the reason "interrupted", and queued ones start again.

## Backup and restore

The overlay makes a dump every day. Each one is restored into a scratch database and its rows are counted before it is kept. The dumps stay on the same server, so **copy them to another place** too. During the check the server holds the database twice, so keep at least twice its size free, plus the stored dumps.

By hand:

```
docker exec atlas-db pg_dump -U atlas -Fc atlas > atlas.dump
docker exec atlas-db createdb -U atlas atlas_restored        # on a new server, first: createuser atlas_app
docker exec -i atlas-db pg_restore -U atlas -d atlas_restored --exit-on-error < atlas.dump
```

Run these in bash or cmd. Windows PowerShell 5.1 damages binary data in `>`, so there write the dump inside the container with `pg_dump -f /tmp/atlas.dump` and fetch it with `docker cp`.

Checked on 2026-12-23: a dump of the seeded demo database was restored into an empty database, and the row counts of sales, plan lines and audit events matched. Everything ATLAS needs is in the database; uploaded files are not kept after import.

## Not done

- No public deployment, domain or TLS certificate.
- No alerts and no copy of the backups to another place; both depend on the server.
- The load test ran on one computer with the demo data (120 series, 54,000 sales rows per workspace): 50 people for one minute, 2,560 requests, no error, 95% of the answers to each page within 0.9 seconds.
- The container image has not been scanned for known weaknesses. The Python and web packages have, without a finding.
