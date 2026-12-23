# Workflow reference points

This is a capability review of public documentation. It informs NEXUS’s first-party workflow design.

| Reference | Documented workflow | NEXUS implementation |
| --- | --- | --- |
| [Intercom Fin procedures](https://www.intercom.com/help/en/articles/13449439-building-fin-procedures) | Procedures can execute steps and ask a teammate for review or approval. | Model selects evidence or proposes opening a booking form. A separate deterministic confirmation transaction commits the booking. |
| [Zendesk handoff and handback](https://support.zendesk.com/hc/en-us/articles/4408824482586-Managing-conversation-handoff-and-handback) | The conversation’s first responder changes between the AI agent and live staff. | A staff takeover pauses normal and in-flight assistant replies. Staff explicitly resume the assistant. |
| [Salesforce Agentforce Testing Center](https://help.salesforce.com/s/articleView?id=005228642&language=en_US&type=1) | Sandbox evaluation supports retrieval, response and action scenarios. | The synthetic suite checks selected source, facts, allowed actions and observed booking invariants. |
| [Retell AI transfer tool](https://docs.retellai.com/build/single-multi-prompt/transfer-call) | Live phone transfer can brief a human operator. | Web inbox operators retain the persistent thread and ticket context during handoff. |
| [Vapi Transfer Call](https://docs.vapi.ai/tools/transfer-call) | Different phone transfer modes define success, failure and fallback. | The demo tracks web handoff state in PostgreSQL. Voice provider integration is deferred. |
