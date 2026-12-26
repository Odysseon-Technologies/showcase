# Security and privacy

The staff and public APIs have distinct credentials and route dependencies. Staff sessions resolve current membership and role on every request. Public sessions resolve an opaque bearer credential and session ID to a database tenant. Tenant-qualified foreign keys prevent several classes of mismatched references. Read queries scope by tenant and, for customers, by public session. The PostgreSQL exclusion constraint prevents overlapping active bookings on the same tenant resource.

The booking request stores a short-lived server-side hold with the exact service, resource, time, session and contact email. Confirmation requires the corresponding opaque token and an explicit approval. The token is stored as a digest. Appointment consent and the booking are recorded in the same transaction as its audit history. Entered contact email is self-reported and may be used only inside the synthetic demo. Staff passwords use Argon2 and demo credentials are local configuration.

The application defaults to loopback and uses a configured Origin allowlist. Browser credentials are sent as Authorization headers and kept in per-tab session storage, so a reload or a discarded background tab does not sign anyone out. Sign-out, a rejected credential or closing the tab removes them. Session storage is readable by any script running on the page, so keep third-party scripts out and set a Content-Security-Policy at any deployment boundary. Access logs are disabled in the development launcher because confirmation URLs contain credentials. Avoid logging request bodies, credentials, contact email and provider prompts. Use HTTPS and configure request body limits and redacted structured logs at any deployment boundary.

The demo database contains synthetic data. An operational process for purging expired sessions, holds, IP-derived rate buckets and contact records is required before external access. Validate the restore procedure and use separate database roles for schema ownership and runtime access before deployment.

## Threat model and evidence

| Boundary | Control | Verification |
| --- | --- | --- |
| Public session vs. staff | Distinct opaque credentials, tenant-qualified database relations and scoped reads. | Public credentials fail at staff endpoints. Cross-tenant staff and public reads are rejected. |
| Confirmation and scheduling | Session-bound hold, exact slot and consent, resource locks, PostgreSQL exclusion constraint and idempotent confirmation. | Forged, expired, foreign-session and unapproved confirmations fail. A race produces one winning hold. Database constraint test rejects an independent overlapping write. |
| Role changes and takeover | Current membership on every request, versioned staff edits and a conversation version checked before persisting model replies. | Changed roles take effect immediately. A model call in flight cannot reply after takeover. |
| Knowledge and model | Draft and approval boundaries, current public version retrieval, typed source selection, loopback provider and deterministic write gates. | Superseded and staff-only chunks are excluded. Model outage remains explicit. Synthetic behavioural checks record observed injection and facts outcomes. |
| Inputs and retention | Fixed-length request ceiling, bounded text or PDF parsing, session expiry, request limits, redacted validation errors and local-only demo reset. | Tests cover limits, valid PDF page provenance, reset refusal and reconstruction in the disposable test database. |
| Recovery | PostgreSQL snapshot backup and isolated restore. | Local restore matched table counts and booking and publication state. |

Current synthetic demo retention is managed through the guarded reset command. Hosting with real customer data requires a retention and deletion policy, encrypted backups, TLS and an externally reviewed deployment configuration.
