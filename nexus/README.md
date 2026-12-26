# NEXUS

NEXUS is an Odysseon Technologies customer operations demo. Two synthetic workspaces share the same appointment workflow, PostgreSQL database model and staff application. The [gate ledger](docs/STATUS.md) describes what has been verified.

## Local quickstart

Use Python 3.13, Node 22.12 or newer and PostgreSQL 18. Copy .env.example to .env with `Copy-Item .env.example .env` on PowerShell or `cp .env.example .env` on Linux/macOS. Set DEMO_STAFF_PASSWORD to a local-only password of 12–128 characters before seeding. The demo uses synthetic contact data.

```shell
docker compose up -d postgres
python scripts/nexus.py bootstrap
python scripts/nexus.py demo
```

Open the [local demo](http://127.0.0.1:5173). The demo command applies migrations, seeds synthetic records and runs the API and Vite. For separate processes use the migrate, seed, dev and web commands. With native PostgreSQL, create fresh nexus_demo and nexus_test databases and point the two environment URLs at them. This installation needs the PostgreSQL btree_gist extension for the overlapping booking constraint. Use dedicated credentials and databases when connecting to an existing cluster.

Choose a demo workspace and book an appointment with an example.test address. Switch to **Staff**, sign in using admin.auto@example.test or admin.hospitality@example.test and the local seed password. Use **Refresh bookings** to read current database records. Staff sign-in, the open page and a booking in progress survive a page reload. Closing the tab or signing out removes them from the browser, and the server ends a staff session after eight hours.

## Verification

```shell
python scripts/nexus.py test
python scripts/nexus.py build
```

The integration runner recreates the schema in the dedicated nexus_test database. Configure TEST_DATABASE_URL accordingly. The browser workflow uses a running demo and creates real synthetic bookings. With Playwright Chromium installed, run `python scripts/nexus.py e2e`. Set NEXUS_BROWSER_CHANNEL=msedge to use Edge instead.

FastAPI documents the live contract at [OpenAPI UI](http://127.0.0.1:8000/docs). See the [architecture decisions](docs/DECISIONS.md), [security notes](docs/SECURITY.md) and [test ledger](docs/TEST_LEDGER.md).

Engineering the Next Frontier · [Odysseon Technologies](https://odysseontech.pages.dev)

## Optional local AI

The demo defaults to MODEL_PROVIDER=disabled. Run a verified llama.cpp Windows CPU build with a pinned Qwen checkpoint and a local API key file.

```text
llama-server --model <gguf-path> --alias qwen2.5-1.5b-instruct-q4-k-m --host 127.0.0.1 --port 8081 --ctx-size 4096 --parallel 1 --no-ui --api-key-file <local-key-file>
```

Set MODEL_PROVIDER=llama_cpp, MODEL_NAME=qwen2.5-1.5b-instruct-q4-k-m, MODEL_BASE_URL=http://127.0.0.1:8081 and the matching MODEL_API_KEY in .env. Restart the API. Only a loopback model address is accepted. See [model provenance](docs/MODEL_PROVENANCE.md).

Use `python scripts/nexus.py reset-demo --confirm-demo` to clear only an explicitly configured loopback nexus_demo database that matches the synthetic seed. This erases local demo activity and recreates the two seeded workspaces.

For the verified Qwen3 configuration, use the pinned Instruct GGUF in [model provenance](docs/MODEL_PROVENANCE.md), alias qwen3-4b-instruct-2507-q4-k-m and the Vulkan build of llama.cpp. The local NVIDIA test ran on port 8082 with --ctx-size 3072 --parallel 1 --device Vulkan1 --n-gpu-layers 99 --batch-size 256 --ubatch-size 128 --flash-attn on. Set MODEL_NAME and MODEL_BASE_URL accordingly. The smaller Qwen2.5 configuration above can still run the same application on CPU.

## Optional Grapht health check

The Java probe uses vendored [Grapht source](third_party/grapht) pinned to the upstream commit to construct a client for the local NEXUS health endpoints. It requires Java 17 and Maven. Run from the project root while the API is running.

```powershell
mvn -f third_party/grapht/pom.xml install
mvn -f tools/grapht-check/pom.xml compile exec:java "-Dexec.args=http://127.0.0.1:8015"
```

Pass the loopback origin of the API you are running. The probe checks liveness and database-backed readiness and exits with an error if either check fails.

### Staff workflow diagram

In the local app, sign in to **Staff** and select **Workflow**. Select a stage to see what happens, follow a related stage or open Schedule, Today or Waitlist. The diagram shows the booking and cancellation paths, waitlist claims, and the activity reflected in Today. It is generated from Grapht during development. The web build consumes the checked-in JSON with its existing TypeScript toolchain.

After installing the vendored Grapht source with the Maven command above, regenerate or verify the JSON from the NEXUS root:

```powershell
mvn -f tools/grapht-check/pom.xml compile exec:java "-Dexec.mainClass=com.odysseon.nexus.tools.AppointmentWorkflow" "-Dexec.args=apps/web/src/appointment-workflow.json"
mvn -f tools/grapht-check/pom.xml compile exec:java "-Dexec.mainClass=com.odysseon.nexus.tools.AppointmentWorkflow" "-Dexec.args=apps/web/src/appointment-workflow.json --check"
```
