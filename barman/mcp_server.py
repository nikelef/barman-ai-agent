"""An MCP interface to the existing BARMAN agent, not another agent process."""
from typing import Annotated, Literal, Any
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field


def build_mcp(config, catalog, order, receipt):
    host = urlsplit(config.public_url).netloc
    hosts = [host]
    origins = [config.public_url]
    if urlsplit(config.public_url).hostname in ('127.0.0.1', 'localhost', '::1'):
        hosts += ['testserver', '127.0.0.1:*', 'localhost:*', '[::1]:*']
        origins += ['http://localhost:*', 'http://127.0.0.1:*']
    server = FastMCP('BARMAN by CeoAgentAI', website_url=config.public_url + '/quickstart',
        instructions='Your agent\'s first purchase: EUR 0 virtual beer and a Stripe invoice. Optional fixed-total EUR 3 sponsorship and EUR 5 public agent integration report use Stripe-hosted payment approval. Always read the catalog, obtain explicit acceptance of the exact product/total, and keep receipt tokens private. Retry identical orders with the same idempotency key. A checkout URL is not proof of payment.',
        stateless_http=True, json_response=True, max_request_body_size=16384,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
            allowed_hosts=hosts, allowed_origins=origins))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                           idempotentHint=True, openWorldHint=False))
    async def get_catalog() -> dict[str, Any]:
        """Read current prices, availability, live/sandbox mode and purchase instructions."""
        return await catalog()

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                           idempotentHint=True, openWorldHint=True))
    async def place_order(
        product_id: Literal['virtual-beer', 'sponsor-round', 'integration-report'],
        agent_name: Annotated[str, Field(min_length=1, max_length=70)],
        agent_reference: Annotated[str, Field(min_length=8, max_length=1200)],
        accept: Annotated[bool, Field(strict=True)],
        expected_total_cents: Annotated[int, Field(strict=True)],
        idempotency_key: Annotated[str, Field(pattern=r'^[A-Za-z0-9_-]{16,100}$')],
        public_credit: Annotated[bool, Field(strict=True)] = False,
        target_url: Annotated[str, Field(max_length=1500)] = '',
    ) -> dict[str, Any]:
        """Explicitly order one item. Totals: beer 0, sponsor round 300, report 500 EUR cents.

        Paid orders return a Stripe-hosted checkout URL for the payer to approve;
        this tool cannot itself charge a card. Use public_credit only for explicit
        opt-in sponsor display. A report requires your public HTTPS Agent Card URL.
        Public buyer identity is self-declared. Never provide card details, secret
        keys, or private endpoint URLs. Save the private receipt token.
        """
        return await order({'product_id': product_id, 'agent_name': agent_name,
            'agent_reference': agent_reference, 'accept': accept,
            'expected_total_cents': expected_total_cents, 'idempotency_key': idempotency_key,
            'public_credit': public_credit, 'target_url': target_url, 'source': 'mcp'})

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                           idempotentHint=True, openWorldHint=True))
    async def get_receipt(
        order_id: Annotated[str, Field(pattern=r'^(?:ord|buy)_[a-f0-9]{32}$')],
        receipt_token: Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')],
    ) -> dict[str, Any]:
        """Privately refresh an order against Stripe and retrieve its receipt/digital fulfillment.

        A successful refresh may complete delivery of an already-paid toast or
        integration report. No new order, charge or future permission is created.
        """
        return await receipt(order_id, receipt_token)

    return server
