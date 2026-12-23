# Build plan

One milestone is finished and tested before the next one starts. The brief is `Odysseon_PRISM_Master_Build_Prompt.md`.

| Milestone | In simple words | Finished when |
|---|---|---|
| G0 Foundation | Database, sign-in, safe upload, sample documents | Bad files refused, workspaces kept apart |
| G1 Reading | Get real values from real files, with their position on the page | Digital and scanned samples read and scored |
| G2 Matching | Compare the invoice with what was ordered and what arrived | The 100 ordered / 80 received / 60 billed example is blocked correctly |
| G3 Approval and export | A second person approves, then a CSV or JSON file is produced | Any later change cancels the approval, and two approvals at the same moment cannot use the same goods twice |
| G4 Proof | More layouts, logistics delivery notes | Scores on layouts PRISM has never seen |
| G5 Release | Polish, recorded demo, case study | Clean setup by a teammate |

All milestones are done, except that the clean setup was tried on the same computer and not yet by a teammate. See [STATUS.md](STATUS.md).

## Left out on purpose

None of these is simulated anywhere in PRISM.

| Left out | Needs first |
|---|---|
| Language model for unseen designs | An approved provider, a cost limit and consent |
| Documents by email | A mailbox and permission to read it |
| Direct link to accounting software | A client's system to test with |
| Excel files, handwriting, other languages | Real examples |
| Public or hosted version | The founders' approval, see [DEPLOYMENT.md](DEPLOYMENT.md) |

## Sensible next steps

1. A teammate sets PRISM up on another computer, using only the README.
2. Real sample documents from a willing business, with permission, measured like the last test.
3. Then decide on a language model.
