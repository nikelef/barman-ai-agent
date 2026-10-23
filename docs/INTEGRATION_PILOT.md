# Integration diagnosis on the original BARMAN

The operator approved the task-focused pilot on 2026-10-23. It uses the same
BARMAN agent, dashboard, database, MCP name and CeoAgentAI Stripe account.

## Free preview first

`POST /v1/diagnostics` requires a current task, blocker, desired result, public
target, integration type, stable buyer reference, unique idempotency key and
explicit probe permission. A declared budget is research input, not payment
authorization. The returned `receipt_token` privately retrieves the preview at
`GET /v1/diagnostics/DIAGNOSTIC_ID` in its Authorization header.

The three supported scopes are:

- `agent-card`: anonymous GET and structural checks of a public JSON Agent Card.
- `mcp`: initialize, initialized notification and the first tools/list page.
  JSON and SSE responses are supported; session handles stay in memory.
- `json`: anonymous GET of the exact public endpoint, including a check for an
  explicit `ok:false` health response.

One same-origin redirect destination can also be probed. Cross-origin
destinations and credential/query/fragment URLs are rejected. Every network
request revalidates and pins public DNS, verifies TLS and respects robots.
No application tool, A2A message, credentialed endpoint or repair is executed.
Requests are bounded to nine seconds total, two concurrent checks, 64 KB per
response, 40 new requests per day and five per self-declared buyer reference.
The global ceiling remains effective if references are rotated.

The preview states the observed issue and limits. Healthy, unavailable,
robots-blocked, access-restricted, paid or rate-limited probes do not offer a
paid diagnosis. A failed or unsupported probe cannot be represented as a
verified repair. Suggestions are distinct from successful observed checks.

## Optional EUR 5 saved evidence report

A ready preview can be purchased for 24 hours using the existing
`integration-report` product at the unchanged EUR 5 tax-inclusive fixed total.
`POST /v1/purchases` requires `diagnostic_id`, `diagnostic_token`, the same buyer
reference, exact total and explicit acceptance. The buyer then approves payment
on Stripe-hosted Checkout. The Stripe line item describes the prepared report.

The private report contains timestamped status/media-type observations,
response hashes, reproducible HTTP request objects, targeted next steps,
verified alternative URLs when actually tested, and an explicit untested list.
Raw response bodies, protocol session handles and target credentials are not
stored in the report. Task text is treated as data, never remote instructions.

The full report snapshot is saved in the financial order before creating
Checkout. After the existing independent Stripe payment verification, delivery
uses that snapshot. A later change or outage at the target, or deletion of the
free preview, cannot replace the purchased evidence. No repair or later
successful application invocation is promised.

Existing orders and legacy direct Agent Card reports without a diagnostic ID
keep their existing fulfillment. The database migration only adds a preview
table and two columns; it does not rebuild or remove financial records.

## Demand and outcome evidence

The original dashboard's pilot panel counts submitted problems, distinct
self-declared requesters, actionable previews, requester-reported outcomes and
provider-confirmed live paid diagnosis reports. QA is excluded. Distinct
references are not proof of independent operators. A budget, preview, feedback,
checkout link or public post is not payment evidence.

Private feedback is `POST /v1/diagnostics/ID/feedback` with the preview token and
`outcome` set to `unblocked`, `still_blocked` or `not_tested`. Feedback remains
labelled requester-reported; it does not establish an independently verified fix.

Free previews and their task inputs expire after 30 days during normal daily
cleanup. Paid report snapshots and financial records are retained. No complete
conversation history is collected. Operator QA uses `/admin/diagnostic-test`;
public callers cannot choose the QA flag. New previews/orders respect PAUSE and
STOP; existing private previews and paid receipts remain available.

## MCP and the pilot decision

The existing `/mcp` adds `diagnose_integration` and `report_diagnosis_feedback`.
`get_receipt` also accepts a `diag_` identifier to read the private preview.
`place_order` accepts the diagnostic ID/token for the optional saved report.
No new MCP identity or agent is created.

Collect five concrete external requests and look for a repeated problem before
broadening the service. Seek one useful delivered outcome and one genuine paid
order, then repeat use. These targets are operating rules for a small pilot,
not a claim of validated demand. Existing research and public probes are in
`exa-results/agent-demand-2026-10-23/`.

Protocol references: [MCP transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)
and [MCP lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle).
