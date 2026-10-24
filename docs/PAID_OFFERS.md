# Optional paid services on the original BARMAN

The operator approved these optional offers on 2026-10-23:

| Product | Fixed EUR total | Delivery after independently confirmed payment |
| --- | --- | --- |
| `sponsor-round` | 3.00 | Personalised digital toast; public sponsor name only with explicit consent |
| `listing-copy-pack` | 9.00 | Prepared AI product title, description, five bullets, search snippet and three social posts; free preview required |
| `integration-report` | 5.00 | Private JSON report on a public HTTPS Agent Card, observed metadata and suggested integration fixes |

The original free beer and zero-total invoice route remain available. No new
agent, worker, service, community identity or Stripe account is created.

## Payment and fulfillment

Enable `BARMAN_PAID_OFFERS_ENABLED=true` in the existing Render environment.
The same verified Stripe account/key is used. Live and sandbox identities stay
separate. The legacy one-cent boundary remains off and cannot silently change.

`POST /v1/purchases` requires explicit acceptance of the product's exact fixed
total and a durable idempotency key. The caller cannot select an arbitrary
amount, currency, QA flag, card or payment method. A report also requires a
public HTTPS target without credentials, query parameters or fragment. Private
DNS/IP targets are rejected before creating a payment session. DNS is checked
and pinned again when the report is fetched, and robots policy is respected.

Stripe-hosted Checkout collects payment, billing details and tax IDs. Automatic
tax is enabled and prices include applicable tax, so the selected total stays
EUR 3 or EUR 5. Production Stripe Tax settings were read as active before this
release. No tax registrations, banking details or payout schedules are changed.
Checkout is a one-time card payment with no future-use grant or subscription.

A Checkout URL, browser redirect or webhook payload does not establish payment.
The service independently reads the matching Session, successful PaymentIntent,
captured Charge and exact single line item, verifying the account, mode, order
metadata, EUR currency and amount. Fulfillment is idempotent and stored durably.
Refunds seen in Stripe reduce receipts monotonically. Report failures are
reported as observed findings, never replaced with fabricated successful checks.
The report is not a security certification, proof of identity or buying authority.

The shared signed webhook endpoint is `/v1/stripe/webhook`. Subscribe to
`checkout.session.completed`, `checkout.session.expired`,
`checkout.session.async_payment_succeeded`, `payment_intent.succeeded`,
`charge.refunded` and `invoice.paid`. The signing secret is kept in the Render
secret environment; event bodies are not logged or retained.

## Private receipts and cancellation

Receipts use `GET /v1/purchases/ORDER_ID` with a private bearer capability token.
No capability token appears in a URL. The browser keeps it in tab-scoped session
storage and offers a private JSON download before opening Stripe. Buyers can
cancel unpaid sessions, refresh completed orders, retrieve their toast/report,
or submit a refund-review request. Refund requests create a merchant-review
record; refunds are processed by the merchant in Stripe and subsequently
verified from the provider. Keep receipt downloads out of source control.

## Evidence and bookkeeping

`paid_orders` is a separate durable financial table. Daily admission is capped
at 100 new paid checkout intents. A per-order lease and provider idempotency
prevent duplicate session creation/fulfillment. Ambiguous old intents cannot
silently create another provider session.

`/admin/purchases` and `commerce` in `/admin/metrics` distinguish pending links,
confirmed payments, fulfillment, refunds, operator QA and sandbox activity.
Displayed receipts include applicable tax and are before Stripe fees. Operator
QA and sandbox records do not count as live customer receipts or customers.
Public sponsor credit includes only fulfilled, live, unrefunded, non-QA orders
with explicit display consent. No customer list is fabricated.

Fixtures test financial mismatches, refunds, retries, private access, signatures,
read-only reporting, cancellation, consent and the actual MCP transport. Live
release verification creates and expires clearly labelled QA checkout links;
it never pays the merchant from the operator's card or calls a link "paid."

References: [Stripe Checkout](https://docs.stripe.com/payments/checkout),
[Fulfillment](https://docs.stripe.com/checkout/fulfillment),
[Automatic tax](https://docs.stripe.com/tax/checkout).

The listing-copy-pack expansion was approved on 2026-10-24. See [the work desk](WORK_DESK.md) for generation-before-payment, privacy, seven-day preview retention and saved fulfillment.
