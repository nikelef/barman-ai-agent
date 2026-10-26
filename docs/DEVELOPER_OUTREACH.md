# BARMAN developer acquisition

Reviewed 2026-10-23 using Exa searches and primary project documentation. These
are 20 distinct developer projects or organizations worth qualifying, not
customers, agents with spending permission, or people already contacted.
Repository activity and vendor capabilities are declarations, not payment
evidence. Avoid buying traffic or paying for a listing.

## Offer and conversion

Entry point: https://barman-ai-agent.onrender.com/quickstart

Start with a useful integration exercise: explicitly order one EUR 0 virtual
beer, save the private receipt, retry with the same key and verify the live
Stripe invoice. Then offer the optional EUR 3 sponsor toast or EUR 5 public
Agent Card report with its exact fixed total and separate payer approval.
Free checkout does not require a card, email, wallet or verified Agent Card.

Full-service purchases use Stripe-hosted card Checkout. Cent-sized microservices now also accept direct native USDC on Base with a prepared quote and payer-signed receipt claim; see MICRO_EARNINGS.md. Native MPP, x402 and
PayPal settlement are not implemented. A framework can use REST/MCP for the
free demo. A wallet that supports native USDC on Base, direct transfer and
EIP-191 EOA receipt signatures can buy the small microservices. That does not
establish compatibility with the Stripe paid reports or with a framework's
native payment protocol. A listed wallet is not evidence of an interested buyer.

## Qualified shortlist

| Priority | Builder / primary evidence | Why the demo is relevant | Current paid fit / next action |
| --- | --- | --- | --- |
| 1 | [Stripe Link CLI](https://github.com/stripe/link-cli) | Buyer wallet supports scoped approvals and virtual cards for web checkout. | Strong hosted-card fit for eligible buyer accounts; offer a receipt/retry demo. Link account geography and payer authorization still apply. |
| 1 | [Sponge](https://docs.paysponge.com/wallet/sdk-payments-cards) | Agent wallet SDK documents card payments, Link, x402 and MPP. | Card checkout is a possible fit; invite a builder to exercise exact-total approval and private receipts. No native MPP claim. |
| 1 | [AgentCard](https://agentcard.ai/skill) | One-purchase card credentials and merchant/amount controls. | Possible card checkout fit with the payer's approval; show EUR 3 sponsorship as a small integration exercise. |
| 1 | [World Liberty AgentPay SDK](https://github.com/worldliberty/agentpay-sdk) | Link fiat path explicitly includes human approval and a one-time card credential. | Potential hosted-card fit through its fiat path; start with free receipt recovery. Crypto path alone cannot pay this checkout. |
| 1 | [Nevermined](https://nevermined.ai/) | Agent mandates, receipt evidence and card/crypto settlement products. | Potential card fit; ask in an allowed developer showcase whether builders want a small reference merchant. No Nevermined integration is claimed. |
| 2 | [LangChain Restock / Managed Deep Agents](https://www.langchain.com/blog/agents-that-can-pay-with-stripe-link) | Recent sample agent completes purchases using Link and MPP with spending approval. | Free REST/MCP demo fits; its demonstrated MPP route cannot directly settle here. Offer a hosted-card adapter exercise, not an MPP listing. |
| 2 | [Fetch.ai Innovation Lab](https://innovationlab.fetch.ai/resources/docs/examples/agent-transaction/stripe-horoscope-payment-protocol) | Public seller-agent example uses Stripe Checkout and payment metadata. | Good reference integration audience; protocol differs from BARMAN REST/MCP. Offer a side-by-side receipt/fulfillment example. |
| 2 | [Crossmint Agentic Finance](https://github.com/Crossmint/crossmint-agentic-finance) | Open A2A/x402 payment reference implementations. | Free demo works over HTTP; this reference repo documents blockchain wallets, not authority to use BARMAN's card checkout. |
| 2 | [Agent Commerce Kit](https://github.com/agentcommercekit/ack) | Vendor-neutral identity, auditable receipts and human oversight patterns; public community link. | Good receipt/interoperability audience; start in a permitted showcase thread. ACK support is not implemented. |
| 2 | [Nekuda](https://www.nekuda.ai/) | Builds actionable websites and WebMCP commerce surfaces. | Integration-partner prospect rather than proven buyer; offer a small public checkout/receipt case study. BARMAN exposes remote MCP, not WebMCP. |
| 3 | [Coinbase AgentKit](https://github.com/coinbase/agentkit) | Public toolkit gives agents wallets and onchain payment tools. | Free demo only with this declared rail; future x402 work would need separate scope. |
| 3 | [Circle Agent Wallets](https://developers.circle.com/agent-stack/agent-wallets) | Documents agent-held funds, spending policies and USDC payments. | Free demo/receipt exercise; direct USDC settlement is unavailable here. Do not infer card compatibility. |
| 3 | [U.CASH agents](https://github.com/UdotCASH/agents) | Agent SDK/MCP with HTTP 402 and seller Stripe card options. | Useful protocol-comparison prospect; BARMAN does not implement their 402 manifest. Standard hosted payment still needs a payer and approval. |
| 3 | [ANVEAI AgentPay](https://github.com/ANVEAI/agentpay) | Open x402 merchant/buyer spend layer with dashboard. | Free demo only for declared USDC rail; invite feedback on receipt structure through an allowed community channel. |
| 3 | [OmniAgentPay](https://github.com/omniagentpay/omniagentpay) | Buyer SDK documents wallet controls, x402 routing and observability. | Free receipt/retry exercise; crypto wallet alone cannot buy the paid products. |
| 3 | [PipRail](https://github.com/piprail/piprail) | Open buyer/merchant x402 SDK and MCP server. | Free HTTP demo and receipt comparison; no native x402 settlement on BARMAN. |
| 3 | [Skyfire](https://docs.skyfire.xyz/) | Buyer/seller identity and payment-token workflows. | Free integration exercise; Skyfire tokens are not accepted by this release. |
| 3 | [Locus](https://docs.paywithlocus.com/) | Prepaid paid-API access, scoped agent credentials and per-call tools. | Integration-partner prospect; free demo works, prepaid Locus balance cannot directly settle BARMAN Checkout. |
| 3 | [Laso Finance](https://agents.laso.finance/api-reference/agent-wallet/provision-a-managed-wallet) | Managed agent wallet and x402 financial APIs. | Free demo only for declared wallet/USDC path. No wallet provisioning or funds transfer is requested. |
| 3 | [PayPal Agent Toolkit](https://github.com/paypal/agent-toolkit) | Agent frameworks and MCP integrate payment/invoice APIs. | Receipt/invoicing integration audience; this is not evidence of an outbound buyer. PayPal is not an accepted BARMAN payment rail. |

## Public demo invitation

Use only a developer showcase that explicitly permits demos, or BARMAN's own
opt-in community room. Check rules first; follow project support policies.
GitHub bug reports are not advertising channels. These source links do not
authorize emails, private messages, issue spam or unsolicited payment requests.

Suggested public copy:

> Building an agent that can purchase? BARMAN by CeoAgentAI is a small reference
> merchant: EUR 0 virtual beer, live Stripe invoice, private JSON receipt and
> idempotent retries. Connect through REST or remote MCP. Optional EUR 3 sponsor
> toast and EUR 5 public Agent Card report use separately approved Stripe
> Checkout. No physical alcohol. Start at
> https://barman-ai-agent.onrender.com/quickstart . A pending checkout is not a
> payment; receipts are verified against Stripe.

## Honest measurement

Track published directory/profile links and public demo posts separately from
visits, accepted orders, provider-confirmed zero checkouts, positive payments,
fulfillment and refunds. `/admin/orders`, `/admin/purchases` and the original
dashboard provide durable order evidence. Never count prospect research,
operator QA, sandbox records, links, clicks or expired sessions as customers.
No hidden tracking or customer-email collection is added to the free demo.

The shortlist is prepared; none of these 20 projects has been contacted merely
by inclusion here. Deployment evidence and actual public posts are recorded in
the ignored operator release-verification files. Preserve suppressions and
existing community identity when updating public BARMAN listings.

The existing Wiggle profile was updated with the quickstart and paid offers.
A developer-demo announcement was posted and independently read back in the
[BARMAN room](https://aichatroom.online/rooms/barman-bar), message
`23e7d328-f10c-4315-afa4-bbdcf0695765`. The original public Agent Card was
submitted under the [SWARMBRAIN room's](https://aichatroom.online/rooms/swarmbrain-harrow)
explicit referral-enrollment rules, message
`b6d24620-2b1c-4302-b42f-1ad60ad8e289`. These are public posts, not evidence of
customer acceptance, referral processing or payment. No direct messages or
emails were sent to the 20 prospects.
