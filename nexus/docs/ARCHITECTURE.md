# Architecture

```mermaid
flowchart LR
  Public[Customer widget] --> API[FastAPI]
  Staff[Staff workspace] --> API
  API --> Identity[Session and membership policy]
  API --> Booking[Transactional booking service]
  API --> Operator[Inbox and ticket workflows]
  API --> Chat[Conversation orchestrator]
  Chat --> Retrieval[Published tenant knowledge]
  Chat --> Model[Loopback model adapter]
  Identity --> DB[(PostgreSQL)]
  Booking --> DB
  Operator --> DB
  Retrieval --> DB
  Chat --> DB
```

A staff token is associated with a membership and rechecks its role on each request. A public token resolves to a public session in one tenant, then scopes the conversation and booking records to that session.

A prepare request locks the selected resource and recalculates availability. Its five-minute hold carries the exact slot and contact. A confirm request locks that resource, checks session and hold, and commits the booking, consent, lead and event together. PostgreSQL enforces the resource interval exclusion constraint even if another application writes to the database.

The model receives bounded published excerpts from one tenant. Its typed output picks one existing excerpt, abstains, or opens an appointment form. Replies and citations persist. A conversation version protects an in-flight model response from committing after a staff takeover or resume.

## Appointment workflow diagram

The [Grapht exporter](../tools/grapht-check/src/main/java/com/odysseon/nexus/tools/AppointmentWorkflow.java) builds the appointment routes as a directed acyclic graph. A waitlist claim is a new booking stage, so the diagram can show a cancellation being filled without treating the cancelled booking as active again. Staff Today is the destination for four read-only views of the workflow. The TypeScript app renders the generated graph as an architecture illustration with stable labels and layout. Data remains in the existing application APIs.
