# REST API

FastAPI serves OpenAPI at /openapi.json and interactive documentation at /docs. The routes below use /api/v1. Requests with staff or public credentials use the Authorization bearer header. The two credential types are distinct. Response headers include an X-Request-ID.

| Route | Access and behavior |
| --- | --- |
| POST /auth/login | Workspace, email and password. Returns an opaque staff credential. |
| GET /staff/me | Current staff role and workspace. |
| POST /auth/logout | Revokes the staff credential. |
| GET /demo/workspaces | Enabled demo mode only. |
| POST /public/sessions | Workspace slug. Returns a public session ID and opaque credential. |
| GET /public/sessions/{id}/services | Public session catalogue. |
| GET /public/sessions/{id}/availability | Public session scoped. Requires service_id, start and end. Dates use tenant local time. |
| POST /public/sessions/{id}/holds | Exact service, resource and start, with appointment email and explicit contact consent. Returns a short-lived confirmation token. |
| POST /public/sessions/{id}/confirmations/{token} | Public session and approved=true. Confirms the stored hold. Retry returns the prior booking. |
| GET /public/sessions/{id}/bookings | Bookings belonging to this session and bookings that match its verified email in the same workspace. |
| GET /bookings | Staff bookings. Optional status is confirmed or cancelled. Use before_start and before_id together to page backwards. |
| GET /bookings/{id} | Staff booking details and recent appointment events. |
| POST /public/booking-recovery/requests | Accepts workspace and email. Sends a verification code to the submitted address without checking whether bookings exist. |
| POST /public/booking-recovery/verifications | Accepts workspace and code. Consumes a valid code and returns a new customer session. |
| GET /public/sessions/{id}/bookings/{booking_id} | Booking details and recent events for the original session or a session that verified the booking email in the same workspace. |
| POST /public/sessions/{id}/bookings/{booking_id}/cancel | Cancel an accessible future booking with explicit approval and the current booking version. |
| POST /public/sessions/{id}/bookings/{booking_id}/reschedule/holds | Temporarily reserve an alternative time for the accessible booking. |
| POST /public/sessions/{id}/bookings/{booking_id}/reschedule/confirmations/{token} | Apply the replacement time with explicit approval. The booking retains its ID. |
| GET /availability | Staff availability under the same rules as the public form. |
| GET /audit-events | Admin only. Optional before event cursor. |
| GET /knowledge/documents | Staff document inventory. Optional after slug cursor. |
| POST /knowledge/documents | Admin or supervisor. Upload UTF-8 Markdown, UTF-8 text or a bounded text PDF as base64 to create a draft. |
| GET /knowledge/documents/{id}/versions/{version} | Staff preview of stored source chunks. |
| POST /knowledge/documents/{id}/publish | Admin or supervisor. Explicit approval and version number publish a single current version. A null version unpublishes. |
| GET /model-status | Configured provider and retrieval mode. |
| POST /public/sessions/{id}/messages | Persist a customer turn and attempt a configured local model reply. |
| GET /public/sessions/{id}/events | Session-scoped conversation state. Optional after message ID. |
| POST /public/sessions/{id}/messages/stream | Streams request progress and a persisted final reply once evidence selection is complete. |
| POST /public/sessions/{id}/handoff | Escalates the isolated conversation and creates or reuses its open ticket. |
| GET /conversations and GET /conversations/{id} | Staff inbox and scoped thread with booking contacts, tickets and model call metadata. |
| POST /conversations/{id}/takeover, /reply and /resume | Staff role and optimistic version checks. Takeover suppresses still-running assistant replies. |
| GET /tickets, GET /leads and GET /customers | Staff access to database records in the active workspace. |
| PATCH /tickets/{id} | Staff ticket state with version check. |
| POST /bookings/{id}/cancel | Authorized staff with explicit approval and current booking version. |
| GET /settings | Staff workspace catalogue and opening hours. |
| PATCH /settings/services/{id} and /settings/resources/{id}/hours/{weekday} | Admin or supervisor versioned editing. |
| GET /settings/memberships and PATCH /settings/memberships/{id} | Administrators can list and update workspace roles with an exact version timestamp. The last administrator is protected. |
| GET /analytics | Staff metrics for inclusive local dates. Returns activity, model usage and booking action counts, including completed reschedules. |
| GET /evaluation | Staff behavioural results for the active tenant. |

A public or staff 401 means the credential is unavailable or expired. A 403 means the current role or request origin is denied. Booking conflicts return a 409. Fixed-length requests above 384 KiB return a 413. Rate limits return 429.

## Recovery email configuration

Set RECOVERY_SMTP_HOST and RECOVERY_SMTP_FROM in the server environment or ignored root .env. Set RECOVERY_SMTP_PORT if the relay uses a custom port. Mode starttls is the default with port 587. Mode tls uses implicit TLS and defaults to port 465. Configure RECOVERY_SMTP_USERNAME and RECOVERY_SMTP_PASSWORD together if the relay requires authentication. Restart the API after changing the environment.

For a local synthetic demo, point the relay at a loopback SMTP capture inbox and use RECOVERY_SMTP_MODE=local with an example.test sender. Plain SMTP is accepted only for loopback in a demo workspace. Demo requests accept synthetic example.test recipients only. A missing or invalid relay configuration returns 503. A relay delivery failure logs its error type without including the email address or code. Customers can request another code after checking the inbox.

Verification codes expire after 10 minutes and are consumed atomically when a session is created. The verified session lasts two hours. Codes travel in request bodies and are stored as digests. Request and verification limits apply, and email verification grants access only to bookings in the selected workspace. [OWASP recovery guidance](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html) · [Python SMTP documentation](https://docs.python.org/3/library/smtplib.html)

## Appointment waitlist

| Method and path | Behavior |
| --- | --- |
| GET /public/sessions/{id}/waitlist | Requests for the session's verified email in the selected workspace. |
| POST /public/sessions/{id}/waitlist | Joins the specified service, inclusive date range and time preference with email consent. One open request per email and service. |
| POST /public/sessions/{id}/waitlist/{entry_id}/leave | Closes a queued request owned by the verified session. Use the offer link to pass on an active offer. |
| POST /public/waitlist/offers/review | Accepts workspace and code from the email link and returns the reserved slot and offer state. |
| POST /public/waitlist/offers/claim | Requires explicit approval. Confirms the held booking and returns the same receipt on a retry. |
| POST /public/waitlist/offers/pass | Releases the hold and offers the slot to the next eligible request. |
| GET /waitlist | Scoped staff waitlist, latest offer state and counts. |

Configure WAITLIST_APP_URL as the customer app origin. The API runs the offer worker when this is set. HTTPS is required except for loopback. The worker uses the recovery SMTP relay, checks persisted offers every few seconds, and retries delivery at most three times. The offer link carries a short-lived code in its fragment. Pending mail contains the code until delivery or closure. The original booking and each waitlist claim have distinct references. It is safe to open an offer link before deciding whether to claim.

The worker uses PostgreSQL row locks for the scheduling and email queues. Before enabling this in another environment, apply migration 0008_waitlist, grant the runtime role access to the two waitlist tables, and configure the app origin and SMTP relay. [PostgreSQL SELECT locking reference](https://www.postgresql.org/docs/current/sql-select.html)

## Staff Today

GET /staff/today requires a staff session. The response includes the workspace-local date, timezone, snapshot time and up to 25 items each for upcoming appointments, schedule gaps, cancellations and reply requests. Cancellations are selected by cancellation event time, even when the original appointment was for a later date. Open windows exclude closed resources, confirmed bookings and active appointment holds. Reply requests include queued handoffs and staff-handled conversations that have received a newer customer message or unanswered handoff.

## Appointment reminders

Set REMINDER_APP_URL to the customer app origin and configure the recovery SMTP relay. The background worker queues one job per current booking version when it enters the 24-hour window. It leases pending jobs, attempts SMTP delivery up to three times and clears delivery codes after sending, exhausting retries or invalidation. A reschedule or cancellation invalidates the previous link. Production relay credentials and the public deployment are separate from this setup.

The email includes links for confirming attendance, rescheduling and cancelling. The links carry a booking-specific code in the URL fragment. The browser exchanges the code in request bodies, and opening a review leaves the appointment unchanged until the customer submits an action. [HTTP safe-method guidance](https://www.rfc-editor.org/rfc/rfc9110.html#name-safe-methods)

| Method and path | Behavior |
| --- | --- |
| POST /public/appointment-reminders/review | Accepts workspace and code. Returns the linked booking revision and attendance status. |
| POST /public/appointment-reminders/confirm | Requires approved=true. Records attendance once. |
| POST /public/appointment-reminders/availability | Accepts date. Lists available times for the linked appointment's service. |
| POST /public/appointment-reminders/reschedule/hold | Accepts resource_id and starts_at. Holds the new time while the original remains booked. |
| POST /public/appointment-reminders/reschedule/confirm | Requires approved=true and confirmation_token from the hold. Moves the original booking. |
| POST /public/appointment-reminders/cancel | Requires approved=true. Cancels the linked booking and lets the waitlist allocator check the freed time. |
