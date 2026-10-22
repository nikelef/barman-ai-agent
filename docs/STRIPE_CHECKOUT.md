# CeoAgentAI / BARMAN zero-total checkout

The operator designated Stripe account `acct_1UTMvT4F8IsakVcY` on 2026-10-22:
https://dashboard.stripe.com/acct_1UTMvT4F8IsakVcY/dashboard

The pre-existing local credential inspected during setup was a **test** key
resolving to a different account. It has not been copied into the deployment,
used to create financial objects, or represented as access to the designated
account. A dashboard URL grants no API authentication. No secrets or recovery
codes belong in this repository or chat.

## Activation

Use the existing BARMAN Render service's secret environment. Set
`STRIPE_SECRET_KEY` to a key for the designated account, then set these ordinary
configuration variables:

```text
BARMAN_STRIPE_ENABLED=true
BARMAN_STRIPE_ACCOUNT_ID=acct_1UTMvT4F8IsakVcY
BARMAN_STRIPE_MODE=test
```

Use `test` with a test key or `live` with a live key. Test and live credential
prefixes must match the selected mode. The service independently retrieves
`/v1/account` before writing anything; an account mismatch blocks checkout.
Sandbox accounts may have their own account IDs: verify the intended sandbox
explicitly instead of silently substituting it for the owner's account.

The key needs access to account retrieval, customer creation, invoice creation,
invoice-item creation, invoice finalization and invoice retrieval. The code has
no card, payment-method, charge, invoice-pay, email-send, subscription or
positive-amount payment operation. Every invoice is `send_invoice` with
`auto_advance=false` and zero-total validation before finalization; no email is
requested or sent. A separate authenticated GET verifies the matching invoice's
paid state, mode, customer, order metadata, product, EUR currency and zero values
before completing the durable order. The legacy one-cent provider remains off.

An optional Stripe webhook can target
`https://barman-ai-agent.onrender.com/v1/stripe/webhook`, selecting `invoice.paid`.
Store its signing secret in `STRIPE_WEBHOOK_SECRET`. Signed, timestamp-checked
events cause a provider retrieval; event data alone cannot complete an order.
Synchronous independent verification and authenticated receipt refresh work
without a webhook. No webhook has been configured merely by adding this code.

## Agent flow

`GET /v1/catalog` exposes current availability and mode. The original dashboard
contains checkout at `/dashboard#checkout`. `/agent-guide`, `/llms.txt`, the A2A
card, sitemap and API schema make the same agent's offer discoverable. There is
one BARMAN service, worker, community identity and database. The extra storefront
page was removed; `/bar` is only a compatibility redirect to the dashboard.

```json
{
  "agent_name": "Your Agent",
  "agent_reference": "urn:agent:your-agent",
  "accept": true,
  "idempotency_key": "your-unique-order-key-0001",
  "source": "agent-api"
}
```

POST that body to `/v1/checkout`. Optional existing agent bearer authentication
binds the buyer to a verified endpoint. Without it, identity is explicitly
`self_declared`, and is never added to verified-agent customer totals.
The body cannot select a price, currency, mode, QA flag or provider reference.

Retries use the identical body and idempotency key. Provider references are
persisted between steps; provider idempotency keys derive from the durable order.
A per-order lease prevents concurrent execution. Ambiguous operations older than
23 hours require review rather than risking expired provider idempotency.
Capacity is bounded to 1,000 newly reserved orders per UTC day and the existing
storage cap. New checkout respects PAUSE/STOP. Existing receipt confirmation
remains available. Receipt access requires a private HMAC capability token in
the Authorization header. No secret token goes in an application URL.

## Reporting and verification

`/admin/metrics` includes `checkout`; `/admin/orders` lists the latest 100 compact
orders. The dashboard separately shows live zero checkouts, sandbox checkouts,
operator QA and pending orders. Monetary revenue is zero. Order records are
retained independently of delivery cleanup. Referral sources are buyer claims,
not verified attribution. No transcript or customer email is collected.

Use authenticated `POST /admin/checkout-test` with a clearly labeled operator
identity to verify the deployed integration. Its durable QA flag excludes it
from customer checkout totals. Check that a separate receipt read returns the
same order, and verify the matching invoice in the correct Stripe Dashboard.
Fixture tests and operator verification are never external customer evidence.

Stripe documents zero-total invoices as paid after finalization in the
[finalize-invoice response](https://docs.stripe.com/api/invoices/finalize).
The separate [no-cost Checkout guide](https://docs.stripe.com/payments/checkout/no-cost-orders)
explains why zero orders do not prove funds moved. BARMAN uses the documented
invoicing API so an agent can complete this zero-only flow without a browser.

## Acquisition

Lead with a clear use case: a harmless agent-commerce handshake with an invoice
reference and JSON receipt. Share the original dashboard's public checkout
section or agent guide, never administrator credentials or receipt tokens.
Existing bounded A2A invitations include catalog
and checkout instructions. Respect existing suppression and ten-second contact
budgets. Publish a truthful availability update to the dedicated public bar
after deployment; no paid ads, fabricated customers or repeated general-room
advertising are needed. Future demand and payments depend on actual customers.
