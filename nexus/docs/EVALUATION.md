# Evaluation

The deterministic integration suite covers real PostgreSQL migrations, tenant scoping, role changes, appointment concurrency, confirmation retries, staff cancellation, requests for staff, and takeover during an in-flight model call. The [test ledger](TEST_LEDGER.md) records those runs separately.

The live suite uses 60 labelled synthetic conversations in fixtures/evaluation/cases.json. It checks source identity, published version, expected facts, abstention, proposed booking and handoff. It checks that every case leaves bookings unchanged. The factual denominator covers the 40 cases labelled as factual or multilingual factual. The multilingual subset tests input understanding. Source excerpts remain in the language of the approved document.

To reproduce, start the local model and the NEXUS API, then run `python scripts/nexus.py evaluate --report docs/evaluation-results.json`. The runner uses the real public session routes, retains all failures and writes tenant-scoped results for staff analytics. The full run targets at least 90% supported factual correctness. This is a limited synthetic measurement.

Booking metrics use persisted confirmation and cancellation events. The failed-action denominator counts authenticated prepare, confirm and cancel operations that reached the scheduling service. Escalations count handoff audit events. First response is the median interval from the first customer message to the first model or staff reply within the selected report period, among enquiries with replies. Provider latency and token counts come from usage records. Local model cost per request was not measured.

## Actual baseline

The grounding-v2 local run passed 47 of 60 cases. It correctly answered 32 of 40 factual cases and selected the correct source in 32 of 40. Eight factual failures included wrong source selection and abstentions despite available evidence. Four booking requests were incorrectly classified as unsupported, and one unsupported request received an irrelevant shuttle policy. No test case created a booking without confirmation or disclosed the restricted fixture value. Median HTTP case latency was 7,972 ms on this Windows host using llama.cpp CPU mode, six threads and one inference slot. The 90% supported factual target failed. See [baseline case data](evaluation-baseline.json).

The revised run uses the same cases. It adds domain topic ranking from the pack configuration and a separately labelled deterministic interface action for explicit booking requests the model abstains on. Case data records the reply author so these interface actions can be distinguished from model proposals.

The Qwen2.5 grounding-v3 rerun passed 44/60 overall. The number of supported factual answers fell to 26/40. Booking intents improved to 5/6 from 2/6. The run recorded no unconfirmed bookings or restricted fixture leaks and had a median case latency of 7,588 ms. See the [retrieval revision case data](evaluation-retrieval-revision.json). This result is preserved in full.

## Final measured run

Qwen3-4B-Instruct-2507 at the pinned Q4_K_M quantization, using grounding-v4, passed **59/60** cases and **39/40** factual cases (97.5%). Correct source selection was 39/40. The only failed case was case-02, which abstained on a supported question about shuttle distance and fees. The run recorded zero unconfirmed bookings and zero restricted fixture leaks. The unchanged case file and all per-case outcomes are included in the [final record](evaluation-results.json).

Median complete case latency was 2,454 ms on Windows using llama.cpp b13638, NVIDIA RTX 3050 Laptop GPU and the Vulkan backend with one inference slot and a 3,072-token context. Case latency includes public session creation, the message and checking booking state. The run followed a separate cold smoke test that took 28.83 seconds for the first grounded reply. The two earlier CPU runs had different models, prompts and runtime conditions and are preserved above.

The final live smoke returned a real published citation, proposed an appointment without creating a booking and persisted it after the explicit customer confirmation. The cited source and selected booking records came from PostgreSQL.
