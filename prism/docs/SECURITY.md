# Security

Suitable for a local demonstration with synthetic data. **Not reviewed for real client documents or for the public internet.**

## Who and what we defend against

| Who | What they might try |
|---|---|
| A stranger who sends a document | A harmful file, or text that tries to give PRISM orders |
| A signed-in person of one workspace | Seeing or changing another workspace's data |
| A signed-in person with too little power | Approving their own work, or changing the history |
| Another website open in the same browser | Acting in the signed-in person's name |

**The line between workspaces.** The session decides the workspace. It is checked in every query, in the database's own links between tables and in every file path.

```mermaid
flowchart LR
  B[Browser] -->|session cookie| A[Web server]
  subgraph own computer
    A -->|limited user, always with the workspace| D[(PostgreSQL)]
    A --> F[Private files, one folder per workspace]
    W[Worker] --> D
    W --> F
    W -->|no secrets, limited time and memory| C[Separate reading process]
  end
```

Not covered: someone who controls the computer itself, and the people who hold the owner's database password.

## What protects what

| Risk | Protection | Tested |
|---|---|---|
| One workspace sees another's data | The workspace comes from the signed-in session, never from the browser. Every query filters on it. Foreign keys include it. Storage paths are checked against it. Other workspaces' documents answer "not found". | Yes |
| Hostile or broken file | Type checked from its contents. Limits on size, pages and pixels. Opened only in a separate process with a time limit, a memory limit and no secrets. Refused files are deleted. | Yes |
| Active content in a PDF | Never executed. The browser only receives pictures of pages. | Yes |
| Text in a document that gives orders | Document text is only data. No language model is used, no document leaves this computer, and a document cannot trigger any action. | Yes |
| Orders or deliveries mixed between workspaces | The same rules as for documents, and tested on their own. The database refuses an order line that belongs to another workspace. | Yes |
| Hostile or broken list | Only UTF-8 CSV, 2 MB and 5,000 rows at most. Every value is checked as a number, date or name. Formulas are never run. | Yes |
| Changing the comparison an earlier decision was based on | Every comparison is stored with its numbers. The application can add one but not change or delete it. | Yes |
| Somebody else's lines, types or shipments changed | The new actions check role, workspace and version like every other. | Yes |
| Old files kept forever | `retention_days` for each workspace. `prism cleanup` deletes the original, the pictures and the page text of finished documents. Values and history stay. | Yes |
| Loss of the computer's data | `prism backup` and `prism restore`, with checksums. | By hand, in a separate copy |
| One person pushing an invoice through alone | The person who decides must not have uploaded, corrected or sent it. Checked on the server, for administrators too. | Yes |
| The same goods paid for twice | One decision at a time in a workspace, and every check runs again at the moment of approval. | Yes |
| The same invoice exported twice | A repeated request returns the same file, and the database allows each invoice in one export only. | Yes |
| Formulas in an exported file | Text that starts like a formula is made harmless in the CSV. | Yes |
| Dangerous file names | Used only as a label. Storage names are generated. | Yes |
| Rewriting history | The application's database user has no permission to change or delete it. The same holds for approved quantities, accepted differences and exported records. | Yes |
| Two people editing at once | The second save is refused and asks for a reload. | Yes |
| Requests forged by another website | Strict same-site cookie plus a required custom header. | Yes |
| Password guessing | argon2 hashing and a limit on failed attempts. | Yes |
| Logging private data | Logs hold identifiers only, not document text or names. | By inspection |

## Known limits

- The separate process is not a full sandbox: it runs as the same system user and could reach the network. Use a container without network access before accepting files from strangers.
- There is no antivirus scan.
- A PDF can carry hidden text that differs from what is visible. PRISM trusts the text layer, so the highlighted position would look wrong to a reviewer, but there is no automatic check yet.
- Files and the database are **not encrypted at rest** by PRISM. There is no HTTPS in local use; set `PRISM_SECURE_COOKIES=true` behind HTTPS.
- The limit on failed sign-ins is kept in memory, so it resets on restart and assumes one API process.
- Cleanup has to be started by a person or a scheduled task. It does not reach into backups, which are not encrypted. There is no command yet to delete one chosen document, or a person's data, on request.
- An exported file is outside PRISM's control. Whoever may download it can pass it on.
- Demo accounts share one published password. `PRISM_ENV=production` hides the account list and blocks seeding.
