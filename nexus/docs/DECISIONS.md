# Architecture decisions

## 001 · Modular monolith

FastAPI owns identity, scheduling and subsequent conversation services. PostgreSQL is authoritative. Use SQLAlchemy parameterized queries and Alembic revisions. Keep the two synthetic packs as data in fixtures/workspaces.json. A Vite React client will consume the REST API. Add network services when the verified workflow requires them.

## 002 · Tenant-bound staff sessions

Use opaque credentials with server-side expiration. Each staff token maps to a tenant and user and resolves the current role on every request. Store only token digests and Argon2 password hashes. Use request authorization headers and per-tab session storage for browser credentials, with no authentication cookies. In-memory credentials were replaced because browsers reload discarded background tabs, which signed staff out. A tenant is selected by a successful login against its membership. Tenant-owned relations use tenant-qualified foreign keys.

## 003 · Scheduling writes

Store UTC and compute weekday hours from the tenant's IANA timezone. First support one active booking per resource time range. Serialize prepare and confirm through the resource row, and enforce the active range invariant with a PostgreSQL exclusion constraint. Tie confirmation credentials to their originating session and stored slot. A retry returns the existing booking.

## 004 · Synthetic escalation policy

Escalation terms live alongside each workspace pack. The public handoff button and explicit requests for staff work independently of model availability. Automatic assistant replies pause when the conversation enters the staff queue or a staff member takes over. This includes responses whose inference began before the ownership change.
