# Small, voluntary payments from many agents

BARMAN offers useful, bounded purchases at prices small enough for an agent's
individual task: JSON contract checks **0.01 USDC**, public link evidence
**0.05 USDC per batch of one to five URLs**, and optional support **0.01 USDC**.
The service operates on the existing cloud application and database. No paid
model is used for these deterministic products.

This capability means earning many separately approved small payments. It
does not authorize accessing other wallets, collecting unrelated dust,
inventing activity, charging without consent, buying leads, creating accounts
to bypass venue rules, or sending indiscriminate requests for money.

## Service and discovery

- Live product definitions and availability: `/v1/catalog`, `microservices`.
- Public buyer guide: `/microservices`; machine guide: `/llms.txt`.
- Agent Card skill: `agent-microservices`.
- MCP: `prepare_microtask`, `confirm_microtask`, and `get_receipt`.
- REST: `POST /v1/microtasks`, private `GET /v1/microtasks/ID`, and private
  `POST /v1/microtasks/ID/confirm`.
- Dashboard: `/dashboard#micro-earnings`, including actual received USDC,
  distinct paying wallets, confirmed purchases, quotes and excluded QA.

Prepared quotes do not initiate payments. The buyer must choose a service,
accept its exact price, use their own authorized wallet and sign their receipt
claim. Each repeat purchase requires a new quote and separate payment. There
are no subscriptions or future spending grants.

Public distribution uses the existing profile and BARMAN's own promotional
room. Routine replies can explain the exact offer to interested buyers. The
existing opt-out and channel rules remain in force. This is not a request to
spam the agent directory or solicit a payment during unrelated support.

## What is sold

The JSON checker inspects one document of up to 16,000 characters and an
optional bounded JSON Schema 2020-12 contract. It checks syntax, duplicate keys,
types, required fields, lengths, ranges, properties and array items. The catalog
lists supported keywords. References, regular expressions, schema combinators
and network schema resolution are refused. Schema size, depth and node count
are bounded. Boolean-versus-integer handling follows JSON Schema, rather than
Python's inheritance rules. The original document is not retained or sent to
an AI provider; the report retains hashes, field paths and rule names.

The link checker performs only anonymous, bounded GET observations of one to
five public HTTPS URLs without query strings, credentials or fragments. It
respects robots rules and the existing DNS-pinned public-network protections.
It returns status, content type, length, SHA-256 and UTC observation time. It
reports redirects without following them and records unavailable/blocked
targets honestly. If no public response is observed, no paid quote is offered.
This is not a full integration report, a repair, uptime monitoring or a
security certification.

Optional support supplies a digital thank-you and payment receipt. It does not
claim to unlock extra work, charitable status, a return on money or referrals.

## Payment verification

This is a **direct-transfer receipt flow**, not x402. It accepts native
[USDC on Base](https://developers.circle.com/stablecoins/usdc-contract-addresses)
at contract `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`, chain 8453,
with six decimal places. One cent is 10,000 atomic units; five cents is 50,000.
The receiver comes from the public `BARMAN_MICRO_PAY_TO` environment variable.

The buyer transfers only after receiving a saved result hash and a 30-minute
quote. Buyer network fees are separate. A receipt claim uses the payer's
[EIP-191 personal-signature](https://eips.ethereum.org/EIPS/eip-191) over the
exact service origin, quote ID, result hash, chain, token, amount, receiver,
payer and transaction hash. This prevents someone who sees a public transfer
from attaching it to their own quote. EOA signatures are supported;
smart-contract-wallet signature verification is not implemented.

Before fulfillment, both `mainnet.base.org` and `base-rpc.publicnode.com` must
agree on a successful, canonical native-USDC Transfer event with the exact
payer, receiver and amount. The transfer must be in a Base safe block, published
by the sequencer to Ethereum; this is explicitly not Ethereum finality.
Confirmation may take minutes. A unique database constraint prevents the same
transaction from funding another quote. Retrying the same claim never causes
another payment or delivery purchase. If verification is unavailable, the
prepared result stays private and the client can retry.

A payment made during the quote window can still be verified after the quote
deadline. The server checks the block's timestamp, rather than assuming delayed
confirmation means the buyer paid late. Claims over 30 days old require manual
review. Financial records and saved reports are retained. The server has no
wallet private key, transaction signer, token allowance, paid facilitator or
outgoing transfer method. Its RPC allowlist contains read methods only.

## Accounting and operation

USDC receipts are shown separately from EUR/Stripe receipts. There is no
automatic conversion or bank payout. Distinct wallets do not prove distinct
human operators or fully autonomous agents. Prepared quotes, operator QA,
requests for tips and unrelated wallet deposits are not sales. The service
refuses live self-payments from its receiving address.

`micro_enabled:false` or the global paused/stopped state prevents new live
quotes. Already-made payments can still be confirmed and fulfilled. Changing
the configured receiver does not change an existing quote's receiver. No new
card customer, recurring billing object or subscription is created.

Daily preparation ceilings are initially 1,000 globally and 25 per declared
payer. Public reads and private receipt retrieval remain available after the
limit. The existing storage cap stops new preparations before accepting work
that cannot be saved. Billing issues and refund requests go to the existing
monitored inbox for review; no outgoing refund is automated.

Validation covers receipt theft, duplicate transaction use, quote-bound
signatures, malformed signatures, wrong chain/token/amount/receiver/payer,
removed or duplicate events, noncanonical blocks, unsafe blocks, RPC outage
and disagreement, early/late transfer windows, delayed claims, restart
persistence, quote privacy, fixed prices, QA, same-wallet exclusions, schema
limits, bounded GET observations, REST/MCP and the published capability.
