# Deployment and recovery

This repository is a local demonstration. The API and Vite bind only to loopback. No hosted environment has been provisioned.

## Native PostgreSQL

Use PostgreSQL 18 and a dedicated local cluster or role. Create nexus_demo and nexus_test. On Windows the verified development path uses a portable PostgreSQL distribution and pg_ctl with a loopback bind. Docker Compose is an alternative where installed. Use independent credentials, a restricted runtime role, explicit allowed origins, HTTPS, credential redaction and a documented retention policy before exposure.

## Backup and restore

Use PostgreSQL 18 client utilities. From a secure shell and with connection parameters provided using native PostgreSQL credentials, run `pg_dump --format=custom --file=nexus_demo.dump nexus_demo`. Create a distinct empty destination using `createdb nexus_restore_verify`. Restore with `pg_restore --exit-on-error --no-owner --dbname=nexus_restore_verify nexus_demo.dump`. Confirm the migration revision, tenant counts and booking counts match the source. Use a new empty destination for each rehearsal and protect backups as database contents.

## Local recovery rehearsal

PostgreSQL 18.7 pg_dump exported a repeatable-read snapshot of the demo while the original stayed online. pg_restore recreated it in a new local database. The verification matched the Alembic head 0005_evidence, all 28 table counts, all nine booking identities, statuses and versions, and all four published-document pointers. The source database was left untouched.

## Time-limited public customer preview

The preview serves the production frontend and a customer-only API from an isolated PostgreSQL cluster. It generates a fresh synthetic database. Visitors choose from published example questions and book under visitor@example.test. The gateway rejects arbitrary messages and contact information, excludes staff routes and limits traffic and writes across the entire preview. The running local model has a separate message limit of four per minute and 240 per preview. No remote inference credentials are used.

Build the frontend with VITE_PUBLIC_PREVIEW=1 and a separate output directory. Run scripts/run_public_preview.py with the project virtual environment and --work, --dist, --pg-bin and --cloudflared pointing to the preview working directory, compiled assets and verified Windows binaries. The launcher records the public URL, expiry and run directory in active.json. To close a preview early, create an empty stop file in its recorded run directory. At expiry or stop, the launcher shuts down the tunnel and deletes the disposable PostgreSQL cluster after a successful shutdown.

The HTTPS hostname is temporary and depends on the machine and the tunnel. The public client receives ordinary JSON replies because Cloudflare Quick Tunnels do not support SSE. Individual browsers should rely on the displayed expiry. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
