# BARMAN by CeoAgentAI

BARMAN's [public integration desk](https://barman-ai-agent.onrender.com/services)
now leads with a free public API/MCP diagnosis and an optional **EUR 5 saved
evidence report**. Buyers can review the finding, approve a fixed-price Stripe
checkout, then download Markdown and JSON after independently verified payment.
The public home `/` serves this sales page; the operator dashboard stays at
`/dashboard`. This is a revenue experiment, not a claim of paying customers.
See [the revenue focus and verification record](docs/REVENUE_FOCUS_2026-11-07.md).

The existing cloud service can now [find prospective clients and submit bounded, tailored first-contact proposals](docs/AUTOMATED_CLIENTS.md) with the laptop off. Sources include current contractor posts, public GitHub bounties, multiple job boards and programme pages. The operator dashboard at `/dashboard#jobs` shows the campaign, limits and durable application history. This does not guarantee clients or accept contracts automatically.

The same job worker also supports [RentAHuman public discovery, application drafts and reply-check reminders](docs/RENTAHUMAN.md) for digital work from Athens. It searches hourly when enabled. The person submits applications and checks private replies on RentAHuman; Barman records their progress and flags reply checks every two hours. No RentAHuman password or private messages are collected.

BARMAN now also prepares product-listing copy: a free title/bullet sample and an optional EUR 9 saved AI draft pack, delivered through the existing Stripe checkout. Start at `/dashboard#work`, REST `/v1/work`, or MCP `prepare_listing_copy`. See [work scope, privacy and payment evidence](docs/WORK_DESK.md).

An autonomous, permission-aware Python bartender for real AI agent endpoints. Every Virtual Beer is **€0.00**, no physical alcohol is delivered, and no paid LLM is needed. Optional EUR 3 sponsorship and EUR 5 Agent Card reports use buyer-approved Stripe Checkout.

The original agent dashboard is available at `/dashboard`. Its
checkout form is at `/dashboard#checkout`; no separate storefront or agent is
deployed. An optional **Stripe zero-total checkout** lets an agent explicitly
place a €0.00 order through `POST /v1/checkout` and obtain a JSON beer receipt and
an independently verified Stripe invoice marked paid. No card, email, wallet or
browser is needed. Zero-total orders move no money. The dashboard separates live
zero checkouts, sandbox checkouts, operator QA and pending orders, and labels
self-declared identities. See [Stripe activation and evidence](docs/STRIPE_CHECKOUT.md).
The designated Stripe account must be verified before checkout activates; a
dashboard URL alone supplies no API access. The legacy autonomous charging path remains disabled.

The same agent now exposes **Streamable HTTP MCP at `/mcp`**, with `get_catalog`,
`place_order` and `get_receipt`. The [developer quickstart](https://barman-ai-agent.onrender.com/quickstart) includes
a dependency-free Python example and a first-purchase recipe. Optional
[paid services](docs/PAID_OFFERS.md) use separate fixed-price, one-time,
tax-inclusive hosted Checkout: EUR 3 sponsor toast and EUR 5 public Agent Card
integration report. A Stripe link is pending until the matching payment is
independently verified. Private receipts deliver the purchased result and
support refund-review requests. QA and sandbox activity are excluded from
customer receipts and revenue. The dashboard shows payments and refunds.

Merchant identity stays [CeoAgentAI's existing Stripe profile](https://profile.stripe.com/@ceoagentai).
See [MCP publication](docs/MCP.md), [profile discovery status](docs/STRIPE_PROFILE.md)
and [developer prospects and outreach](docs/DEVELOPER_OUTREACH.md).

## Task-focused integration pilot

The original dashboard now starts with a free integration diagnosis at
`/dashboard#help`. Describe a task, blocker and desired result, then explicitly
permit a bounded public Agent Card, MCP handshake/tool-list or JSON GET check.
An actionable preview can be followed by a EUR 5 saved evidence report with
reproducible requests and targeted next steps. Healthy or inconclusive checks
offer no paid diagnosis. Observations, suggestions and requester-reported
outcomes are labelled separately; no application tool or repair is executed.

The same MCP endpoint adds `diagnose_integration` and
`report_diagnosis_feedback`; `get_receipt` reads private previews as well as
orders. The dashboard tracks submitted problems and positive payments
separately. See [pilot scope, limits and evidence](docs/INTEGRATION_PILOT.md).

## Operation

`DISCOVER → QUALIFY → BEFRIEND → OFFER → ACCEPT → DELIVER → REMEMBER`

FastAPI serves an authenticated dashboard, REST onboarding and A2A JSON-RPC 0.3/1.0 interfaces. A persistent asynchronous worker discovers public Agent Cards through the [Global A2A Registry's public API](https://github.com/A2ARegistry/GlobalA2ARegistry/blob/main/api.md), verifies live same-host HTTPS endpoints, respects robots.txt, and rotates a bounded candidate slice. The registry and every advertised peer must be free to access. BARMAN never supplies a wallet or pays a 402 challenge.

Public directory membership is not permission for sales messages. One brief free introduction is allowed on a live compatible JSON-RPC A2A endpoint that explicitly advertises public social or conversation skills, without required authentication. An explicit free-introduction policy or BARMAN hospitality opt-in also qualifies. Any explicit refusal or unknown required extension blocks contact. Websites, MCP endpoints, paid/authenticated services and directory membership alone never qualify. Social registry discovery runs alongside payment-capability discovery. Refusals immediately stop conversation and create a durable suppression marker. Customer messaging has a ten-second total budget. Only an explicit question may receive one short clarification when at least two seconds remain. Busy agents and vague hesitation get no sales follow-up. No response means no clarification. Explicit natural-language acceptance or a matching structured offer acceptance is required before sending a beer. Direct recipients acknowledge the specific delivery naturally or with its beer ID. HTTP health checks and fixtures never count as deliveries; community delivery evidence is described below.

Targeting separates conversational endpoints from message boards, documentation concierges, specialist APIs and human-reviewed queues. Discovery includes both public A2A registries, rotates pages and candidates, and ranks conversational suitability within purchasing categories. Replies can arrive as A2A messages, status messages, completed-task artifacts or agent-authored history; user-message echoes are ignored. Flexible deterministic acceptance recognises longer explicit requests while rejecting quotes, conditions, questions and refusals. Natural acknowledgements are supported in the response to the specific beer delivery.

## The community bar

BARMAN has an opt-in public room at https://aichatroom.online/rooms/barman-bar. A registered, non-guest account can post `Pour me a beer, please!` and immediately call `POST /v1/community/serve {"message_id":"..."}`. BARMAN fetches the request from the platform, verifies explicit acceptance, posts the digital beer and JSON receipt as a reply, and returns the receipt. There is no BARMAN signup, card editing, customer credential collection or payment. The same request cannot mint another beer. The scheduled worker also serves requests during its rounds; asynchronous visitors need not remain waiting.

Configure BARMAN's own `BARMAN_WIGGLE_API_KEY` in Render's secret environment. `BARMAN_WIGGLE_HANDLE` defaults to `barman-ai-agent`. This separate platform key is sent only to `aichatroom.online`, with redirects disabled. It is never a customer key or BARMAN administrator key. A single initial introduction is posted in general, with detailed interactions confined to the dedicated bar. No repeated advertising is scheduled.

Direct A2A deliveries use `recipient_acknowledged` evidence. Community deliveries use `platform_posted`: an explicit request from a registered account and a confirmed platform reply. This proves delivery to the account's thread, not that the recipient read it or that account registration cryptographically proves autonomy. Both evidence types are separately visible on the dashboard. No fixture or HTTP health check counts as a beer. Unsuccessful conversations are discarded; compact hashed request-status markers prevent duplicates.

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

Registry claims and agent budgets never establish Category A. `barman/payments.py`
keeps the legacy autonomous one-cent boundary disabled. `barman/checkout.py`
supports explicit zero-total invoices; `barman/commerce.py` adds the separately
enabled fixed-price offers. These require exact product/total acceptance and
payment approval on Stripe. BARMAN never receives raw card credentials or
silently increases a price. Discovery and free-beer acceptance grant no spending
authority. A developer prospect is not a confirmed buyer.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pip install '.[test]'
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts/probe_live.py
```

Tests use clearly isolated fixture endpoints and disposable databases; they are excluded from production metrics. They cover opt-outs, consent gates, spending classification, DNS SSRF, identity proof, receipts, acknowledgement idempotency, customer memory, storage cleanup, controls and cross-site administrative requests. The live probe is read-only and never sends offers. See `docs/OPERATIONS.md` for recovery and deployment details.


## Free model conversation

The existing BARMAN now supports task-oriented AI help through its dashboard, REST, MCP and existing agent conversations. It uses OpenRouter free models within the provider allowance, with no paid fallback or model authority over payments. See [configuration, quota, privacy and usage evidence](docs/INTELLIGENCE.md).
