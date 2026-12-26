# Test ledger

| Gate | Command | Result |
| --- | --- | --- |
| G0 | python -m pip check, clean local virtual environment | Exit 0, no broken requirements |
| G0 | python -m alembic upgrade head, clean PostgreSQL 18.7 demo database at revision 0001_foundation | Exit 0 |
| G0 | python -m nexus.seed | Exit 0, seeded the synthetic auto and hospitality workspaces |
| G0 | python -m pytest -q tests/test_foundation.py | Exit 0, 10 passed in 4.88s. One Starlette TestClient deprecation warning. |

Windows, Python 3.13.1, Node 22.12.0, npm 10.9.0 and PostgreSQL 18.7. PostgreSQL was started from a portable package in the local workspace. The integration suite uses the dedicated nexus_test database.
| G1 | python -m alembic upgrade head and python -m nexus.seed | Exit 0, upgraded the local demo database to 0002_scheduling. |
| G1 | python -m pytest -q | Exit 0, 16 passed in 5.51s with the same Starlette deprecation warning. |
| G1 | npm run build | Exit 0 after declaring Vite CSS types. TypeScript and Vite production build succeeded. |
| G1 | python e2e/booking.py with NEXUS_BROWSER_CHANNEL=msedge | First run found an ambiguous service label. After replacing it with an explicitly associated label, both workspace flows passed. Both bookings survived browser reload and staff sign-in. |
| G2 | python -m alembic upgrade head, python -m nexus.seed and python -m pytest -q | Exit 0, revision 0003_knowledge applied and 25 deterministic tests passed in 7.32s. |
| G2 | python e2e/grounding.py with Qwen 1.5B local model, grounding-v1 | Exit 1. The model abstained on a documented shuttle policy. The prompt was revised to select a retrieved source without copying a quote. |
| G2 | python e2e/grounding.py with authenticated loopback Qwen 1.5B and grounding-v2 | Exit 0. Published shuttle source was selected in 3.53 seconds end to end. Booking proposal produced no booking until the explicit user approval. The confirmed appointment persisted. |
| G3 | python -m alembic upgrade head and python -m pytest -q | Exit 0, 29 passed in 9.31 seconds. Tests covered lead creation, scoped tickets, optimistic updates, cancellation and suppression of an in-flight assistant reply during takeover. |
| G3 | python e2e/booking.py and python e2e/handoff.py with Edge | Exit 0. Both customer bookings and staff reloads passed. The customer received the operator reply and the assistant stayed paused. Earlier browser attempts surfaced ambiguous test locators, which were scoped to the active view. |
| G4 | python -m alembic upgrade head and python -m pytest -q | Exit 0, revision 0005_evidence applied. 31 tests passed in 19.81 seconds, including tenant-scoped metrics and persisted SSE reply events. |
| G4 | python -m nexus.evaluate --api-url http://127.0.0.1:8001 --output evaluation-results.json, grounding-v2 | 47/60 cases passed and 32/40 factual cases were supported. No unconfirmed booking or fixture leak was observed. Median case latency measured 7,972 ms under concurrent development activity. The 90% factual target failed. |
| G5 | python -m pytest -q after request validation hardening | Exit 0, 32 passed. Tests verified payload limits and that a validation response does not echo a staff password. |
| G4 | Full unchanged 60-case rerun against Qwen2.5-1.5B, grounding-v3 | Exit 1. 44/60 cases passed and 26/40 factual cases were supported. Direct booking intent handling improved from 2/6 to 5/6 while factual accuracy declined. Zero unconfirmed bookings or fixture leaks. Median case latency 7,588 ms. |
| G5 | python scripts/nexus.py bootstrap, migrate, seed and build from a local checkout | Exit 0. Clean Python and Node installs from the lockfiles, migrations, synthetic seeds and a production frontend build succeeded. npm reported zero vulnerabilities during this install. |
| G5 | pg_dump --format=custom --snapshot followed by pg_restore --exit-on-error --no-owner | Exit 0. Source snapshot and isolated restore matched on migration head, 28 table counts, nine bookings and four published-document pointers. |
| G5 | python scripts/nexus.py test from a local checkout | Exit 0, 33 passed. Included destructive reset verification only in the dedicated test database. Starlette TestClient emitted one upstream deprecation warning. |
| G5 | python scripts/nexus.py test, build and e2e from a local checkout | Exit 0, 34 passed in 26.20 seconds. Edge verified both bookings and the live-configured staff handoff. Vite production build succeeded. The sole test warning is an upstream Starlette TestClient deprecation. |
| G5 | python e2e/live_chat.py in Edge against the authenticated loopback Qwen model | Published source citation and persisted SSE reply were verified in the running browser app. |
| G5 | python scripts/nexus.py test and python scripts/nexus.py build following role-management changes | Exit 0, 35 passed in 14.02 seconds with one upstream deprecation warning. TypeScript and Vite production build passed. Live administrator read confirmed the four workspace roles after API restart. |
| G4 | python e2e/grounding.py against Qwen3-4B-Instruct-2507, Vulkan | Exit 0. Real published answer with citation in 28.83 s on the cold first turn, followed by a proposed booking and a persisted customer-confirmed transaction. |
| G4 | python -m nexus.evaluate --api-url http://127.0.0.1:8001 --output evaluation-qwen3.json | Exit 0. 59/60 overall, 39/40 factual, 39/40 correct source, zero unconfirmed bookings and zero restricted fixture leaks. Median complete case 2,454 ms. |
| G5 | Edge browser smoke after activating Qwen3 on a local checkout | Exit 0. Browser consumed the SSE stream and displayed the actual published citation. Live model status declared the Qwen3 alias. |
| Public preview | python scripts/nexus.py test | Exit 0. 36 passed in 18.47 seconds, with one existing Starlette deprecation warning. |
| Public preview | VITE_PUBLIC_PREVIEW=1 and Vite production build | Exit 0. Customer-only bundle built and type-checked. |
| Public preview | e2e/public_preview.py with Edge against the public HTTPS URL | Exit 0. Both tenants returned live citations and confirmed bookings. Staff endpoints, API docs and requests with an unapproved origin were rejected. |
| Interface release | TypeScript and Vite production builds | Exit 0 for the staff-enabled and public-preview bundles. |
| Interface release | python e2e/interface.py | Exit 0 in Edge. Checked desktop staff navigation, live analytics, keyboard focus and the 390 px mobile booking and assistant layout. |
| Interface release | python scripts/nexus.py e2e and python e2e/live_chat.py | Exit 0. Both demo tenant bookings persisted, staff handoff paused the assistant, and the model returned a streamed citation. |
| Interface release | axe-core WCAG 2 and 2.1 A/AA rules | Zero automated violations in desktop customer, staff schedule, and mobile booking and assistant views, across 21, 25 and 22 applicable rules respectively. |
| Interface release | e2e/public_preview.py over the published HTTPS URL after updating the bundle | Exit 0. Both tenants returned live citations and confirmed synthetic bookings. Existing public scope and expiry retained. |
| Interface release | python scripts/nexus.py test | Exit 0. 36 passed in 25.72 seconds. One existing upstream TestClient deprecation warning. |
| Appointment management | Alembic upgrade against the private local demonstration database | Applied revision 0006_appointment_management. |
| Appointment management | python scripts/nexus.py test | Exit 0. 40 passed in 31.41 seconds. One existing upstream TestClient deprecation warning. |
| Appointment management | python scripts/nexus.py build | Exit 0. TypeScript and Vite build passed. |
| Appointment management | python e2e/appointments.py with Edge against loopback | Exit 0. Verified confirmation, rescheduling and cancellation, the updated customer receipt, and the staff status filter and event history. |
| Email recovery | Alembic upgrade against the private local demonstration database | Applied revision 0007_email_recovery. |
| Email recovery | python scripts/nexus.py test | Exit 0. 43 passed, with the existing upstream TestClient deprecation warning. |
| Email recovery | python scripts/nexus.py build | Exit 0. TypeScript and Vite build passed. |
| Email recovery | Edge at 390 px with a loopback SMTP capture inbox | Exit 0. Booked in a separate browser context, received the actual SMTP message, recovered the booking reference, rescheduled and cancelled. No horizontal page overflow. |
| Hosted SMTP recovery | Edge mobile and Ethereal SMTP/IMAP | Exit 0. Received the actual verification code through the hosted inbox. Recovered the original booking from a fresh browser context, then rescheduled and cancelled it. Local application bound to loopback only. |
| Waitlist | Alembic upgrade against the private demo database | Applied revision 0008_waitlist. |
| Waitlist | python scripts/nexus.py test | Exit 0. 45 passed in 32.38 seconds, with the existing upstream TestClient warning. Checked verification requirements, matching and time preferences, holds and fallback, tenant isolation and competing claims. |
| Waitlist | python scripts/nexus.py build | Exit 0. TypeScript and Vite build passed. |
| Waitlist | Edge mobile and Ethereal SMTP/IMAP | Exit 0. Verified signup by email, cancelled the original booking, received the opening offer over authenticated hosted SMTP and claimed it from a fresh browser. Verified identical start and end times and resource, and staff status changing to Claimed. |
| Staff Today | python scripts/nexus.py test | Exit 0. 47 passed in 34.14 seconds, with the existing TestClient deprecation warning. Covered local-date boundaries, tenant access, cancellations, holds, schedule exceptions and reply lifecycle. |
| Staff Today | python scripts/nexus.py build | Exit 0. TypeScript and Vite build passed. |
| Staff Today | Edge, private loopback | Exit 0. Checked appointments and cancellations against their real booking references, verified gaps, followed a pending reply directly to Inbox and confirmed the staff reply. Desktop and 390 px mobile layouts and streamlined navigation passed. |
| Appointment reminders | Alembic upgrade against the private demo database | Applied revision 0009_appointment_reminders. |
| Appointment reminders | python scripts/nexus.py test | Exit 0. 49 passed in 23.12 seconds. One existing upstream TestClient warning. Covered the delivery window, proof scope and expiry, competing attendance confirmations, stale versions, rescheduling, cancellation and Today-to-Waitlist state. |
| Appointment reminders | python scripts/nexus.py build | Exit 0. TypeScript and Vite build passed. |
| Appointment reminders | Edge and Ethereal SMTP/IMAP against loopback | Exit 0. Confirmed attendance, used the reschedule action in the same tab, rejected the stale link, received a replacement reminder, cancelled from it, and claimed the identical slot from the waitlist email. Staff Today linked to the claimed waitlist row. |
| Grapht submodule | Maven install from pinned source with Java 17 | Exit 0. All 360 upstream tests passed. |
| Grapht health check | Maven compile and exec against the loopback NEXUS app | Exit 0. The Grapht-wired client reported /health/live live and /health/ready ready. |
| Appointment workflow diagram | Local Maven export and --check | Exit 0. The checked-in graph matches the pinned Grapht DAG. |
| Appointment workflow diagram | python scripts/nexus.py build and e2e/appointment_workflow.py | Exit 0. Edge verified desktop routes, keyboard navigation, mobile reading order and absence of horizontal overflow, and the link to Today. |
| Interactive workflow and customer workspace | Grapht export and --check, TypeScript and Vite build | Exit 0. Stage details and destinations match the compiled Grapht data. |
| Interactive workflow and customer workspace | Edge desktop/mobile via e2e/appointment_workflow.py and e2e/interface.py | Exit 0. Verified all five stage destinations, keyboard focus, customer recovery and waitlist entry, assistant navigation, real booking confirmation and mobile layout. |
| Video-informed interface refinement | npm run build | Exit 0. TypeScript and Vite production bundle built locally. |
| Video-informed interface refinement | Edge at 1440 px and 390 px via e2e/today_design.py | Exit 0. Verified API-backed Today counts, all activity filters, appointment drilldown and focus return, and no mobile horizontal overflow. |
| Video-informed interface refinement | Edge via e2e/appointment_workflow.py and e2e/interface.py | Exit 0. Verified Grapht destinations, actual customer booking confirmation, current-booking status link and focus, keyboard navigation, analytics and mobile layout. |
| Video-informed staff Waitlist | npm run build and Edge via e2e/waitlist_design.py | Exit 0. Verified status filters, selected request details and no mobile horizontal overflow against the private loopback preview. |
| Video-informed staff Schedule | npm run build and Edge via e2e/schedule_design.py | Exit 0. Verified availability request, status filter, selected booking history, mobile booking expansion and no horizontal overflow. |
| Video-informed staff Inbox | npm run build and Edge via e2e/inbox_design.py | Exit 0. Verified conversation selection, real thread display and mobile layout. |
| Video-informed regression | Edge via e2e/appointment_workflow.py and e2e/interface.py | Exit 0. Verified Grapht destinations, actual customer booking, keyboard focus, staff analytics and mobile workspace layout after the staff screen changes. |
| Video-informed staff Analytics | npm run build and Edge via e2e/analytics_design.py | Exit 0. Verified the date request, recorded activity meter and 390 px mobile layout without horizontal overflow. |
| Sessions across a reload | npm run build, pytest and Chrome via e2e/session_restore.py, e2e/booking.py, e2e/appointments.py, e2e/handoff.py, e2e/interface.py, e2e/analytics_design.py and e2e/appointment_workflow.py | Exit 0, 49 API tests passed. Verified that staff sign-in, the open page, a customer hold, verified bookings and email links survive a reload, and that expiry and sign-out clear them. The previous build failed session_restore.py. |
