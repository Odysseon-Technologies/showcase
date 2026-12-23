# API

The full description is at `/api/v1/openapi.json` while PRISM runs. The path carries the version: a change that would break a caller gets `/api/v2`.

Rules for every call:

- Sign in first. The session is a cookie, and the workspace always comes from it.
- Everything except reading needs the header `X-PRISM-Request: 1`.
- A change to a document needs `expected_version`. If somebody else saved first, the answer is 409 `VERSION_CONFLICT`.
- Errors look like `{"error": {"code": "…", "message": "…"}}`.

## Example: from sign-in to a corrected value

PowerShell, with PRISM running. It asks for the password, which is `PRISM_DEMO_PASSWORD` in `.env`.

```powershell
$api = "http://localhost:8010/api/v1"
$h = @{ "X-PRISM-Request" = "1" }
$password = Read-Host "Demo password"
$body = @{ email = "reviewer@meridian.example.test"; password = $password } | ConvertTo-Json
Invoke-RestMethod "$api/auth/sign-in" -Method Post -Headers $h -Body $body -ContentType application/json -SessionVariable s

# Upload. curl.exe comes with Windows.
$cookie = ($s.Cookies.GetCookies($api) | ForEach-Object { "$($_.Name)=$($_.Value)" }) -join "; "
$made = curl.exe -s -H "X-PRISM-Request: 1" -b $cookie -F "file=@fixtures/documents/02-wrong-total.pdf" "$api/documents" | ConvertFrom-Json

# Look. Repeat until "state" is no longer "queued" or "processing".
$doc = Invoke-RestMethod "$api/documents/$($made.id)" -WebSession $s
$doc.issues | Select-Object code, message

# Correct the total.
$total = $doc.fields | Where-Object key -eq "grand_total"
$fix = @{ value = "1180.00"; reason = "Supplier confirmed"; expected_version = $doc.version } | ConvertTo-Json
Invoke-RestMethod "$api/documents/$($doc.id)/fields/$($total.id)" -Method Patch -Headers $h -WebSession $s -Body $fix -ContentType application/json
```

## All addresses

| Call | What it does |
|---|---|
| `POST /auth/sign-in`, `POST /auth/sign-out`, `GET /auth/me` | Session |
| `POST /documents` | Upload a file, read in the background |
| `GET /documents`, `GET /documents/{id}` | The queue, and one document with values, evidence and problems |
| `GET /documents/{id}/pages/{n}/image` | A page as a picture |
| `GET /documents/{id}/history` | Who did what, when and why |
| `PATCH /documents/{id}/fields/{field}` | Correct a value |
| `POST /documents/{id}/lines`, `POST /documents/{id}/lines/{row}/remove` | Add or remove a line |
| `POST /documents/{id}/type` | Say what the document is and read it again |
| `POST /documents/{id}/lines/{row}/order-line` | Tie a line to an order line |
| `POST /documents/{id}/validate`, `POST /documents/{id}/process` | Check again, read again |
| `POST /documents/{id}/submit`, `/approve`, `/reject`, `/reopen`, `/accept` | Decisions |
| `GET /orders`, `GET /orders/{id}`, `POST /procurement/imports` | Orders and deliveries, and their CSV import |
| `GET /exports`, `POST /exports`, `GET /exports/{id}/download` | Exports |
| `GET /insights` | Figures of this workspace |
| `GET /health`, `GET /ready` (without `/api/v1`) | Is it running, is the database there |
