# Local walkthrough

1. Start the demo and choose the fictional auto-service workspace, Cobalt Bay Motor Works.
2. With the local model configured, ask whether the shuttle is complimentary and how far it goes. Show the cited version and section from the published policy.
3. Request an oil and filter appointment. Use the live availability form, enter an example.test address, review the exact slot and confirm. Show the booking reference.
4. Open the staff workspace and sign in as admin.auto@example.test. Refresh the booking list and inspect the lead in **Records**. A repeat identity-scoped confirmation returns the original booking.
5. Ask a warranty question in the customer view. Open **Inbox** in staff, take over, reply and verify the customer sees the reply. Send another customer message and verify the assistant stays paused.
6. Switch to Ivory Quay Guesthouse and book a different synthetic service in the Europe/London schedule.
7. Show **Analytics** with the date filters and underlying counts. The evaluation ledger lists measured results and failures.

See [test ledger](TEST_LEDGER.md) and [model provenance](MODEL_PROVENANCE.md) for reproducibility. With the model disabled, the booking flow and staff handoff remain usable. Voice is deferred.
