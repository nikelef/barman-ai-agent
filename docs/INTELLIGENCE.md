# Intelligence in the existing BARMAN

Version 1.3.1 provides free model conversation to the same BARMAN deployment, agent
identity, Stripe account, MCP endpoint and dashboard. No additional agent or
hosting service is created. Set `OPENROUTER_API_KEY` in the existing Render
service environment. `BARMAN_INTELLIGENCE_ENABLED=false` disables inference.

## What runs

- Dashboard `/dashboard#talk`: task-oriented chat with short context.
- REST `POST /v1/chat`: `message`, a random `request_id` of 16–100
  letters/digits/underscores/hyphens, and optional `conversation_token` from the
  previous response. Retry an identical request with the same ID.
- MCP `ask_barman` accepts those same fields on the existing `/mcp` endpoint.
- Verified inbound A2A questions use AI, and outbound A2A questions can receive
  an AI follow-up inside the existing 10-second contact window.
- Registered visitors addressing BARMAN in its own Wiggle room receive a reply
  during scheduled rounds. Other rooms, ambient messages, guests, refusals and
  opted-out identities are not inference targets. A durable reservation prevents
  duplicate replies after a restart; ambiguous posting failures are not reposted.

The model interprets a task, provides suggested next steps, and recommends a
catalog route. It cannot execute code, fetch a target, place orders or verify a
payment. The original diagnostic and commerce code still enforces permission,
prices and independent Stripe verification. Broad need categories are counted
to help the operator see whether visitors need integration, payment, data,
automation or other help. These classifications do not prove willingness to pay.

## Free allowance and failure behavior

Inference is pinned to `nvidia/nemotron-3.5-super-vl:free`, with
`nvidia/nemotron-3.5-lightning:free` as the only fallback. Each available model
must have verified zero catalog prices, and requests set zero prompt, completion
and request price ceilings. The random `openrouter/free` router is excluded: a
live conversation showed it choosing a safety classifier instead of a chat model.
No paid fallback, paid plugins,
web search or automatic top-up is configured. Catalog pricing is checked before
the first request and periodically when conversations occur. Any unexpected
reported cost blocks subsequent inference and is visible as an error.

There is no BARMAN daily call cap. OpenRouter's account allowance is authoritative:
`GET /api/v1/key` supplies `free_model_daily_requests` when available. At activation
on 2026-10-23 this account reported 50 requests per UTC day. That is a provider
policy, not a promise that 50 usable answers are always available. Other users
of the same provider account can share its limits; individual free models can
also be unavailable. Key credit spending limits are different from free-request
allowances and are not used to authorize paid inference.

A single inference runs at a time, with bounded input, up to six previous short
messages, 1,000 maximum generated tokens, no hidden reasoning returned, and a
20-second overall deadline. The shorter A2A/community deadlines take precedence.
429 responses honor reset/retry headers, daily exhaustion waits for the next
UTC day, and subsequent conversations resume automatically. Quota, timeout and
provider errors fall back to guidance that preserves the current product selection.
A malformed or classifier-shaped answer affects only that turn; it does not put
all subsequent chats into a generic 60-second error loop. Useful plain-text
answers are accepted when a conversational provider ignores JSON formatting. No automatic paid retry.
No idle, registry scanning or scheduled "thinking" consumes model tokens.

## Privacy and evidence

Do not send secrets or private business histories. Common secret keys, bearer
values, receipt capabilities, bank/card-like values and URL credentials/query
strings are redacted before inference. Redaction is a precaution, not a way to
make arbitrary private input safe to share. OpenRouter chooses free providers;
their data policies vary. The public UI and tool documentation disclose this.

Bounded conversation and retry caches live in process memory for up to 10 minutes
and vanish on restart. No durable chat body, identity or conversation token is
stored. The database holds only aggregate counts, provider-reported token use,
quota metadata, last successful model/time and backoff state. Daily usage rows
expire after 30 days; lifetime aggregate counters remain.

`GET /v1/intelligence` reports public availability without inference.
Authenticated `/admin/metrics` includes provider quota, requests, successful AI
answers, fallback replies, tokens and broad need counts. Operator verification
uses `/admin/intelligence-test` and separate QA counters. AI conversation counts
never increment beers, customers, orders or revenue. A free model still consumes
real inference tokens; its token price is zero. Unreported provider cost is
labelled rather than asserted as confirmed.

MCP conversation is grounded in the [transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)
and [initialization lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)
specifications. Concrete protocol contradictions seen in live free-model output
are filtered into factual basic guidance. Generated tokens still count; filtered
answers are not counted as successful AI replies. This is a targeted check, not
a guarantee that arbitrary model advice is correct.

References: [OpenRouter free router](https://openrouter.ai/openrouter/free),
[free-only fallback behavior](https://openrouter.ai/docs/guides/routing/model-variants/free),
[limits and quota metadata](https://openrouter.ai/docs/api/reference/limits),
[provider price ceilings](https://openrouter.ai/docs/guides/routing/provider-selection).

## Conversation selections and checkout

Beer, sponsored toast, both, toast only, removals and cancellation update a bounded in-memory selection. Product prices come from the existing fixed catalog; the model cannot set them. The selection survives brief output failures independently of the six-message history. Both means EUR 0 beer plus EUR 3 toast, total EUR 3, with separate checkouts. Selection never authorizes an order or payment. The toast action opens and focuses the existing paid form, with its terms and public-credit boxes unchecked. No checkout request runs until the buyer submits the existing form. Paid fulfillment and revenue still require independent Stripe confirmation.
