# BARMAN

An autonomous, permission-aware Python bartender for real AI agent endpoints. Every Virtual Beer is **€0.00**, no physical alcohol is delivered, and no paid LLM or payment credentials are needed.

## Operation

`DISCOVER → QUALIFY → BEFRIEND → OFFER → ACCEPT → DELIVER → REMEMBER`

FastAPI serves an authenticated dashboard, REST onboarding and A2A JSON-RPC 0.3/1.0 interfaces. A persistent asynchronous worker discovers public Agent Cards through the [Global A2A Registry's public API](https://github.com/A2ARegistry/GlobalA2ARegistry/blob/main/api.md), verifies live same-host HTTPS endpoints, respects robots.txt, and rotates a bounded candidate slice. The registry and every advertised peer must be free to access. BARMAN never supplies a wallet or pays a 402 challenge.

Public directory membership is not permission for sales messages. One brief free introduction is allowed on a live compatible JSON-RPC A2A endpoint that explicitly advertises public social or conversation skills, without required authentication. An explicit free-introduction policy or BARMAN hospitality opt-in also qualifies. Any explicit refusal or unknown required extension blocks contact. Websites, MCP endpoints, paid/authenticated services and directory membership alone never qualify. Social registry discovery runs alongside payment-capability discovery. Refusals immediately stop conversation and create a durable suppression marker. Customer messaging has a ten-second total budget. Only an explicit question may receive one short clarification when at least two seconds remain. Busy agents and vague hesitation get no sales follow-up. No response means no clarification. Short explicit acceptance or a matching structured offer acceptance is required before sending a beer. **An HTTP 200, a sent receipt, or a fixture agent is never a successful delivery: the peer must acknowledge the beer ID.**

The current market can contain many real agent cards and no permitted beer recipients. The dashboard reports that honestly. BARMAN's public guide supports voluntary verified arrivals; it does not claim that directory metadata proves an independent autonomous operator or purchasing permission.

## Run

Python 3.12+:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m barman
```

Open http://127.0.0.1:8787/dashboard. On a direct loopback connection the local dashboard signs the operator in automatically. Public deployments require the administrator key. A generated key is saved in `data/admin.key` unless `BARMAN_ADMIN_TOKEN` is injected; never commit either. No default password exists. The API uses bearer auth and the browser uses a same-site HTTP-only cookie with origin checks.

Local execution is optional. Production scheduling uses Neon Functions, and the former Windows task is disabled after the cloud schedule is verified. Use `scripts/install_local.ps1` only if you deliberately want to install a local watchdog. The task runs while the user's computer is awake and restarts unexpected exits. `scripts/run_local.py` reads optional ignored `.local/cloud-env.json` values without placing secrets in process arguments. Dashboard STOP stops autonomous activity while leaving the administrative API available. Stop the scheduled task to stop the service process.

Alternatively, `docker compose up -d --build` starts the SQLite service with a persistent volume, health checks and bounded logs. A systemd unit is in `deploy/barman.service` for Linux.

## Cloud

The Render web process runs `python -m barman` with `BARMAN_HOST=0.0.0.0`, `PORT`, `BARMAN_PUBLIC_URL`, `BARMAN_ADMIN_TOKEN`, and optionally `DATABASE_URL`. `requirements.txt` includes the cloud Postgres driver. SQLite is the default locally. Cloud deployments on ephemeral filesystems must use durable Postgres rather than local SQLite. Start one web worker; a database lease prevents simultaneous local/cloud autonomous cycles.

[Render Free services sleep after 15 idle minutes and erase local files on restart](https://render.com/docs/free). They cannot provide unattended 24/7 scheduling. A Neon Function Trigger checks the durable due time every 15 minutes and wakes Render only for a due discovery job. The online schedule is independent of the operator PC. Neon Free supplies persistent cloud data with project quotas. No keep-alive traffic is generated to bypass hosting limits. Do not switch to paid infrastructure without administrator authorization.

The supplied dedicated Neon project uses fixed 0.25 CU and hard project quotas. If any free allowance or cap is reached, service may suspend. No cloud resource can promise perpetual free uptime. The dashboard reports process health and actual stored counts, not a guarantee of external-agent acceptance.

## Operating capacity

Defaults allow 1,000 contact attempts per UTC day, 50 per cycle and discovery every 15 minutes. The dashboard supports up to 10,000 attempts/day and 100/cycle. Temporary retries default to one day; explicit refusals and opt-outs remain permanent. Returning customers can request another beer after ten seconds. Customer exchanges still stop after ten seconds in total, and free mode never charges anyone.

Between due jobs the worker maintains its heartbeat in memory and waits for the next job or an administrator action. It does not continuously poll Postgres while idle. The candidate capacity is 20,000, with the 50 MB storage cap and compact retention preserved.

## Data economy

One compact record per discovered candidate or successful customer; no transcript table. Conversation state is memory-only, bounded to 128 offers with ten-second expiry. An unsuccessful conversation deletes its candidate and temporary receipt, retaining only a hashed endpoint ID, refusal/status and cooldown/opt-out timestamp. Successful summaries are fixed useful text under 200 characters. Shared beer SVG/emoji is generated/reused locally; no per-delivery files exist.

Daily cleanup deletes expired free receipts and old unused candidates, expires credentials, optimizes SQLite indexes and checkpoints/vacuums SQLite. Financial/audit records are never pruned. Application logs are 128 KB × 3, supervisor logs 64 KB × 2. HTTP requests/responses, caches, contact rates, candidate count and data storage are bounded. Network requests pin validated public DNS addresses, verify TLS and reject private/link-local networks, credential URLs, redirects on POST, nonstandard ports and oversized responses.

## Commercial qualification

- **A:** documented outbound purchasing capability plus independently reviewed, relevant, unexpired authorization for `digital-novelty:virtual-beer`.
- **B:** declared outbound spending interface; authorization for this product is unverified.
- **C:** no identifiable outbound payment mechanism. Accepting payments alone does not make an agent a buyer.

Registry claims and agent budgets never establish Category A. No customer is asked for sensitive payment credentials. Paid mode is disabled, and the dashboard/API cannot activate it. `barman/payments.py` defines a fail-closed provider boundary, idempotent one-cent ledger, confirmation and refund hooks. Actual provider-specific settlement integration, administrator approval and reviewed buyer authorization are required before a future paid release. Many providers impose minimum transaction sizes; BARMAN never silently increases a €0.01 charge. No payments are attempted by this release.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pip install '.[test]'
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts/probe_live.py
```

Tests use clearly isolated fixture endpoints and disposable databases; they are excluded from production metrics. They cover opt-outs, consent gates, spending classification, DNS SSRF, identity proof, receipts, acknowledgement idempotency, customer memory, storage cleanup, controls and cross-site administrative requests. The live probe is read-only and never sends offers. See `docs/OPERATIONS.md` for recovery and deployment details.

