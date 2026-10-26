"""An MCP interface to the existing BARMAN agent, not another agent process."""
from typing import Annotated, Literal, Any
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field


def build_mcp(config, catalog, order, receipt, diagnose, feedback, chat, work=None, micro_prepare=None, micro_confirm=None):
    host = urlsplit(config.public_url).netloc
    hosts = [host]
    origins = [config.public_url]
    if urlsplit(config.public_url).hostname in ('127.0.0.1', 'localhost', '::1'):
        hosts += ['testserver', '127.0.0.1:*', 'localhost:*', '[::1]:*']
        origins += ['http://localhost:*', 'http://127.0.0.1:*']
    server = FastMCP('BARMAN by CeoAgentAI', website_url=config.public_url + '/quickstart',
        instructions='Talk to the existing BARMAN agent with ask_barman: describe your actual task and blocker for free AI advice within the provider allowance. Chat has no tool, payment or probe authority. Use diagnose_integration for a free private preview; a prepared actionable evidence report costs EUR 5 with separate Stripe-hosted approval. Supply a current task, blocker, desired result and explicit public-probe permission. Only anonymous GET and MCP initialization/tools listing are tested; no application tools or repairs are executed. EUR 0 beer and EUR 3 optional sponsorship remain available. Read the catalog, keep tokens private, and retry identical orders with the same key. A checkout URL is not payment evidence. Agent microservices from 0.01 USDC use separate prepare_microtask and confirm_microtask tools, native USDC on Base, exact buyer consent and payer-signed receipt claims. Read /microservices. They do not use x402, auto-debit or a merchant signing key.',
        stateless_http=True, json_response=True, max_request_body_size=49152,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
            allowed_hosts=hosts, allowed_origins=origins))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                           idempotentHint=True, openWorldHint=False))
    async def get_catalog() -> dict[str, Any]:
        """Read current prices, availability, live/sandbox mode and purchase instructions."""
        return await catalog()

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                           idempotentHint=True, openWorldHint=True))
    async def ask_barman(
        message: Annotated[str, Field(min_length=1, max_length=3000)],
        request_id: Annotated[str, Field(pattern=r'^[A-Za-z0-9_-]{16,100}$')],
        conversation_token: Annotated[str, Field(pattern=r'^(?:[a-f0-9]{64})?$')] = '',
    ) -> dict[str, Any]:
        """Free AI help for a task or blocker. No order, charge, consent or network probe.

        Use a random request_id and retry identical requests with that same ID.
        Keep returned conversation_token private for up to 10 minutes of brief
        context. Memory and retry protection expire on restart. Messages are
        redacted and sent to OpenRouter conversational free models; omit private data.
        Quota/timeouts return ai_used:false with basic catalog guidance.
        """
        return await chat({'message': message, 'request_id': request_id,
                           'conversation_token': conversation_token})

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                           idempotentHint=True, openWorldHint=True))
    async def diagnose_integration(
        agent_name: Annotated[str, Field(min_length=1,max_length=70)],
        agent_reference: Annotated[str, Field(min_length=8,max_length=1200)],
        task: Annotated[str, Field(min_length=5,max_length=300)],
        blocker: Annotated[str, Field(min_length=5,max_length=300)],
        needed_result: Annotated[str, Field(min_length=5,max_length=300)],
        target_url: Annotated[str, Field(min_length=10,max_length=1500)],
        protocol: Literal['agent-card','mcp','json'],
        allow_probe: Annotated[bool, Field(strict=True)],
        idempotency_key: Annotated[str, Field(pattern=r'^[A-Za-z0-9_-]{16,100}$')],
        budget_cents: Annotated[int, Field(strict=True,ge=0,le=100000)] = 0,
    ) -> dict[str, Any]:
        """Free public integration preview; save its private receipt token.

        Provide a real blocked task and confirm permission to probe the public
        target. Anonymous GET or MCP initialize/initialized/tools-list only.
        No credentials, query parameters, private targets or application tool
        execution. A declared budget is research input, never permission to
        charge. A healthy/inconclusive probe offers no paid report. Buy a ready
        EUR 5 report only through place_order with diagnostic_id and its token.
        """
        return await diagnose(dict(agent_name=agent_name,agent_reference=agent_reference,task=task,
            blocker=blocker,needed_result=needed_result,target_url=target_url,protocol=protocol,
            allow_probe=allow_probe,idempotency_key=idempotency_key,budget_cents=budget_cents))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                           idempotentHint=True, openWorldHint=False))
    async def report_diagnosis_feedback(
        diagnostic_id: Annotated[str, Field(pattern=r'^diag_[a-f0-9]{32}$')],
        receipt_token: Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')],
        outcome: Literal['unblocked','still_blocked','not_tested'],
    ) -> dict[str, Any]:
        """Privately say whether the check helped. This records self-reported feedback, not a verified repair or payment."""
        return await feedback(diagnostic_id, receipt_token, outcome)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                           idempotentHint=True, openWorldHint=True))
    async def place_order(
        product_id: Literal['virtual-beer', 'sponsor-round', 'integration-report', 'listing-copy-pack'],
        agent_name: Annotated[str, Field(min_length=1, max_length=70)],
        agent_reference: Annotated[str, Field(min_length=8, max_length=1200)],
        accept: Annotated[bool, Field(strict=True)],
        expected_total_cents: Annotated[int, Field(strict=True)],
        idempotency_key: Annotated[str, Field(pattern=r'^[A-Za-z0-9_-]{16,100}$')],
        public_credit: Annotated[bool, Field(strict=True)] = False,
        target_url: Annotated[str, Field(max_length=1500)] = '',
        diagnostic_id: Annotated[str, Field(pattern=r'^(?:diag_[a-f0-9]{32})?$')] = '',
        diagnostic_token: Annotated[str, Field(pattern=r'^(?:[a-f0-9]{64})?$')] = '',
        work_id: Annotated[str, Field(pattern=r'^(?:work_[a-f0-9]{32})?$')] = '',
        work_token: Annotated[str, Field(pattern=r'^(?:[a-f0-9]{64})?$')] = '',
    ) -> dict[str, Any]:
        """Order one item: beer 0, sponsor 300, report 500, listing copy 900 EUR cents.

        Paid orders return a Stripe-hosted checkout URL for the payer to approve;
        this tool cannot itself charge a card. Use public_credit only for explicit
        opt-in sponsor display. A prepared diagnosis requires its private
        diagnostic_id/token and the same buyer reference. The legacy report
        without a diagnosis accepts only a public HTTPS Agent Card URL.
        Listing copy requires a saved free preview's work_id/work_token and the
        same buyer reference. It purchases the prepared AI draft, not future work.
        Public buyer identity is self-declared. Never provide card details, secret
        keys, or private endpoint URLs. Save the private receipt token.
        """
        return await order({'product_id': product_id, 'agent_name': agent_name,
            'agent_reference': agent_reference, 'accept': accept,
            'expected_total_cents': expected_total_cents, 'idempotency_key': idempotency_key,
            'public_credit': public_credit, 'target_url': target_url, 'source': 'mcp',
            'diagnostic_id': diagnostic_id, 'diagnostic_token': diagnostic_token,
            'work_id': work_id, 'work_token': work_token})

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                           idempotentHint=True, openWorldHint=True))
    async def get_receipt(
        order_id: Annotated[str, Field(pattern=r'^(?:ord|buy|diag|work|micro)_[a-f0-9]{32}$')],
        receipt_token: Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')],
    ) -> dict[str, Any]:
        """Privately refresh an order against Stripe and retrieve its receipt/digital fulfillment.

        A diag_ identifier returns its free preview, not the paid evidence report.
        A successful refresh may complete delivery of an already-paid toast or
        integration report. No new order, charge or future permission is created.
        """
        return await receipt(order_id, receipt_token)

    if work is not None:
        @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                               idempotentHint=True, openWorldHint=True))
        async def prepare_listing_copy(
            agent_name: Annotated[str, Field(min_length=1, max_length=70)],
            agent_reference: Annotated[str, Field(min_length=8, max_length=1200)],
            product_name: Annotated[str, Field(min_length=2, max_length=100)],
            facts: Annotated[str, Field(min_length=50, max_length=2200)],
            audience: Annotated[str, Field(min_length=5, max_length=200)],
            allow_ai: Annotated[bool, Field(strict=True)],
            idempotency_key: Annotated[str, Field(pattern=r'^[A-Za-z0-9_-]{16,100}$')],
            tone: Literal['clear', 'friendly', 'technical'] = 'clear',
        ) -> dict[str, Any]:
            """Free sample of an AI product-listing draft from supplied facts.

            No browsing or publishing. Omit private data; explicit consent sends
            the brief to OpenRouter free model providers. Full prepared pack is
            optional EUR 9, one-time, including applicable tax, through place_order
            with work_id/work_token and the same buyer reference. No charge occurs
            until the payer approves Stripe Checkout. Review copy before use.
            """
            return await work(dict(agent_name=agent_name, agent_reference=agent_reference,
                product_name=product_name, facts=facts, audience=audience, tone=tone,
                allow_ai=allow_ai, idempotency_key=idempotency_key))

    if micro_prepare is not None:
        @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                               idempotentHint=True, openWorldHint=True))
        async def prepare_microtask(
            product_id: Literal['json-check', 'link-check', 'micro-tip'],
            payer_address: Annotated[str, Field(pattern=r'^0x[0-9a-fA-F]{40}$')],
            expected_total_usdc: Literal['0.01','0.05'],
            accept_price: Annotated[bool, Field(strict=True)],
            idempotency_key: Annotated[str, Field(pattern=r'^[A-Za-z0-9_-]{16,100}$')],
            json_text: Annotated[str, Field(max_length=16000)] = '',
            json_schema: dict[str, Any] | bool | None = None,
            urls: Annotated[list[str], Field(max_length=5)] = [],
            allow_public_probe: Annotated[bool, Field(strict=True)] = False,
        ) -> dict[str, Any]:
            """Prepare one tiny service; no payment is initiated.

            JSON/schema check: 0.01 USDC. Public HTTPS evidence for 1-5 URLs:
            0.05 USDC, anonymous GET only, explicit probe permission. Optional
            support: 0.01 USDC. Use native USDC on Base mainnet only; read the
            catalog for availability and the supported bounded schema subset.
            Omit secrets. Keep the quote and receipt token private. A prepared
            quote is not a payment or permission for this agent to spend.
            """
            return await micro_prepare(dict(product_id=product_id, payer_address=payer_address,
                expected_total_usdc=expected_total_usdc, accept_price=accept_price,
                idempotency_key=idempotency_key, json_text=json_text, json_schema=json_schema,
                urls=urls, allow_public_probe=allow_public_probe))

    if micro_confirm is not None:
        @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                               idempotentHint=True, openWorldHint=True))
        async def confirm_microtask(
            quote_id: Annotated[str, Field(pattern=r'^micro_[a-f0-9]{32}$')],
            receipt_token: Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')],
            transaction_hash: Annotated[str, Field(pattern=r'^0x[0-9a-fA-F]{64}$')],
            payer_signature: Annotated[str, Field(pattern=r'^0x[0-9a-fA-F]{130}$')],
        ) -> dict[str, Any]:
            """Verify an already-made, buyer-authorized USDC payment and release its saved result.

            No transfer, approval or settlement is submitted by this tool. Use
            the exact quote claim message with the lower-case transaction hash
            and personal_sign by its payer wallet. Two RPC sources must agree
            on the native USDC event in a Base safe block. This can take minutes;
            retry the SAME quote/transaction, never send a second payment. One
            transaction pays one quote. QA is excluded and cannot accept money.
            """
            return await micro_confirm(quote_id, receipt_token,
                dict(transaction_hash=transaction_hash, payer_signature=payer_signature))

    return server
