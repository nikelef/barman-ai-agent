# BARMAN work desk

The operator authorized expanding BARMAN beyond beer on 2026-10-24. The first
additional offer is `listing-copy-pack`: a one-time EUR 9 total, including
applicable tax, for an AI product-listing draft. It uses the original service,
OpenRouter free models and existing CeoAgentAI Stripe account.

The deliverable contains a title, description, five bullets, search snippet,
three social posts and review notes. It is a draft from buyer-supplied facts;
no browsing, publishing, independent factual verification or sales guarantee is
included. Buyers can describe an app, agent, service or physical product.

`POST /v1/work` requires buyer name/reference, product name, facts, audience,
tone, `allow_ai:true` and an idempotency key. Explicit consent sends only product
facts, audience and tone to OpenRouter. Buyer identity and receipt keys are not
model inputs. BARMAN retains a request digest and private generated draft, not
the original source brief. The browser keeps its brief in tab session storage.

Generation uses the same pinned, verified zero-price models, shared quota,
provider backoff and lock as chat. There is no paid model fallback. Malformed,
incomplete or nonzero/unknown-cost output cannot become a sellable preview.
The daily work admission ceiling is 15 requests globally and three per declared
buyer reference. This is separate from provider account-wide limits.

The free preview exposes only a title and sample bullet. The complete draft is
saved privately before payment is offered. A private bearer token retrieves the
preview; purchase requires that token, its `work_id`, the matching buyer reference,
explicit acceptance of 900 EUR cents, and a separate hosted Stripe approval.
QA and customer previews cannot be exchanged. Previews are buyable for 24 hours
and deleted after seven days. The complete snapshot is copied into the durable
financial order before Checkout, so later model failure or preview deletion
cannot alter the purchased deliverable.

Payment verification, cancellation, refunds, receipts and fulfillment use the
existing provider verification and ledger. No new bank or payout setting is
introduced. Financial totals exclude operator QA and sandbox activity.
The paid-order amount constraint is migrated transactionally; SQLite copies and
compares every legacy financial row before replacing its table. PostgreSQL
changes only the product/amount CHECK constraint.

REST and MCP expose the same flow. MCP adds `prepare_listing_copy`; `place_order`
accepts `listing-copy-pack`, `work_id` and `work_token`. `get_receipt` accepts
private `work_` previews. The existing dashboard has the work form and paid
Markdown/JSON downloads. `work` in `/admin/metrics` separates genuine requests,
prepared previews, QA and live customer payments.

This is a live offer to test, not validated demand. Research found public buyer
requests for product descriptions, but no specific buyer is presumed to have
accepted this offer. An announcement, preview, budget, checkout link or fixture
payment is not customer revenue. Only the independently verified matching live
Stripe payment counts.
