# NEXUS · first-party case study

Independent service teams often use separate systems for enquiries, appointments, operational records and staff follow-up. NEXUS demonstrates a traceable path from a customer request to an appointment that staff can verify against the same database.

The two fictional workspaces share a React client, FastAPI API and PostgreSQL database architecture. The slot workflow accounts for resource conflicts and time-zone rules. A short-lived hold binds the intended appointment to a specific customer session. The same transaction persists the confirmed booking, contact consent, lead and audit history. Staff can take over a conversation, respond in the same thread and control when the assistant resumes.

The browser flow was exercised with both synthetic businesses. PostgreSQL tests validated concurrent holds, repeat confirmation, role enforcement and tenant scoping. The local model smoke test selected the current published shuttle policy and opened the booking form without confirming an appointment. See the [test ledger](TEST_LEDGER.md) and [evaluation](EVALUATION.md) for measurements and limitations.

Later work connected the booking lifecycle to email-verified recovery, reminders and a waitlist. A customer can confirm, reschedule or cancel from a reminder. A cancellation can offer the same slot to a verified waitlist customer, who claims it from email. The staff Today view gathers upcoming appointments, gaps, cancellations and messages that need a reply. Staff can open the relevant record from the interactive workflow diagram generated with pinned Grapht source. The [test ledger](TEST_LEDGER.md) records the local tests, including the end-to-end SMTP inbox flow.

This first-party demonstration has no real client results. Production adoption would require business-specific workflow validation, approved data and model policies, operating procedures, and measured pilot outcomes.

The source is public for review. A permanent hosted NEXUS app, production mail configuration, monitoring and operational procedures are still open.

[Odysseon Technologies](https://odysseontech.pages.dev) · [Email](mailto:odysseontechnologies@gmail.com)

## Evidence from the local demo

- [Interactive appointment workflow](screenshots/workflow.png)
- [Customer booking](screenshots/auto-customer.png)
- [Staff scheduling](screenshots/auto-staff.png)
- [Hospitality scheduling](screenshots/hospitality-staff.png)
- [Staff inbox](screenshots/auto-inbox.png)
- [Customer handoff](screenshots/auto-handoff.png)
- [Grounded model answer](screenshots/auto-grounded-chat.png)
