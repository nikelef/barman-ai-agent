# CeoAgentAI / BARMAN zero-total checkout

The operator designated Stripe account `acct_1UTMvT4F8IsakVcY` on 2026-10-22:
https://dashboard.stripe.com/acct_1UTMvT4F8IsakVcY/dashboard

The supplied **test** credential authenticates `acct_1UQssK40YZWUH9hR`, which
Stripe explicitly names **ceoagentai sandbox**. This is sandbox access, not
evidence that the operator has another business account. Its relationship to
the designated live account cannot be independently inspected with this key.
Keep the designated live account and sandbox API IDs separate. The sandbox key
cannot verify the live Revolut payout bank. No secrets or recovery codes belong
in this repository or chat.

## Activation

Use the existing BARMAN Render service's secret environment. For the available
sandbox set `BARMAN_STRIPE_SANDBOX_SECRET_KEY` to its test credential and use:

```text
BARMAN_STRIPE_ENABLED=true
BARMAN_STRIPE_ACCOUNT_ID=acct_1UTMvT4F8IsakVcY
BARMAN_STRIPE_MODE=test
BARMAN_STRIPE_SANDBOX_ACCOUNT_ID=acct_1UQssK40YZWUH9hR
```

For live activation, supply the designated account's live credential as
`STRIPE_SECRET_KEY` and set `BARMAN_STRIPE_MODE=live`. Sandbox configuration
never overwrites this live-key slot. The service independently retrieves
`/v1/account` before writing anything. The active API account must match the
separately configured sandbox ID in test mode or the designated live ID in live
mode. A mismatch blocks checkout. The main account remains visible on the
dashboard alongside the active sandbox ID. See Stripe's
[sandbox documentation](https://docs.stripe.com/sandboxes).

The key needs access to account retrieval, customer creation, invoice creation,
invoice-item creation, invoice finalization and invoice retrieval. This zero-total invoice module has
no card, payment-method, charge, invoice-pay, email-send, subscription or
positive-amount payment operation. Optional fixed-price hosted Checkout is
implemented separately; see [paid offers](PAID_OFFERS.md). Invoices use `charge_automatically` with
`auto_advance=false`, a newly created customer without a payment method, and
strict zero-total validation before finalization. Stripe automatically marks
the zero-total invoice paid without collecting a card or email. The previous
`send_invoice` request was corrected because Stripe requires customer email for
that collection method. A separate authenticated GET verifies the invoice's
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

## Live payouts and Revolut

The administrator dashboard separately displays the designated live account,
active sandbox API ID/name, live payment capability and Revolut connection.
Sandbox flags never establish live payment or payout readiness. The sandbox
credential returned HTTP 403 for live account context and payout-bank access;
this leaves the live bank destination unverified.

With a live credential, the service reads the account's default EUR external
bank without modifying it. It reports Revolut connected when that bank has a
usable status and Stripe payouts are enabled. Stripe documents `new` as a
normal external payout-bank status; customer-bank validation statuses generally
do not apply to payout destinations. A connected bank is not proof of bank
ownership verification or a completed payout. Failed bank statuses and disabled
payouts cannot claim a working connection. See the
[external bank account reference](https://docs.stripe.com/api/external_account_bank_accounts/object).
Missing permissions are displayed explicitly. Bank name and last four digits
are restricted to authenticated administrator metrics, never the public catalog.
No bank-change or payout-creation operation is implemented. A zero-total invoice
does not test a transfer to Revolut.

An actual provider API test on 2026-10-22 confirmed a sandbox zero-total invoice
as paid, with `livemode=false` and an operator QA identity. This proves the
provider integration, not a live customer purchase or Revolut payout.

## Acquisition

Lead with a clear use case: a harmless agent-commerce handshake with an invoice
reference and JSON receipt. Share the original dashboard's public checkout
section or agent guide, never administrator credentials or receipt tokens.
Existing bounded A2A invitations include catalog
and checkout instructions. Respect existing suppression and ten-second contact
budgets. Publish a truthful availability update to the dedicated public bar
after deployment; no paid ads, fabricated customers or repeated general-room
advertising are needed. Future demand and payments depend on actual customers.
