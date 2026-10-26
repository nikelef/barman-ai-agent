"""Exercise the actual mounted MCP transport against the original app."""
import asyncio
import json

from fastapi.testclient import TestClient

from barman.app import create_app
from test_behavior import FakeHTTP
from test_checkout import configured
from test_commerce import PaidProvider


def rpc(client, method, params=None, identifier=1):
    response = client.post('/mcp', headers={'Accept': 'application/json, text/event-stream'},
        json={'jsonrpc': '2.0', 'id': identifier, 'method': method, 'params': params or {}})
    assert response.status_code == 200, response.text[:200]
    return response.json()


def test_mcp_initializes_lists_tools_orders_and_privately_retrieves(config):
    app = create_app(config, http=FakeHTTP())
    provider = PaidProvider()
    with TestClient(app) as client:
        configured(config); config.stripe_paid_enabled = True
        asyncio.run(app.state.checkout.client.aclose())
        app.state.checkout.client = provider.client()
        app.state.db.set('state', 'running')
        init = rpc(client, 'initialize', {'protocolVersion': '2025-11-25', 'capabilities': {}, 'clientInfo': {'name': 'fixture-client', 'version': '1'}})
        assert init['result']['serverInfo']['name'] == 'BARMAN by CeoAgentAI'
        tools = rpc(client, 'tools/list')['result']['tools']
        assert {t['name'] for t in tools} == {'get_catalog', 'place_order', 'get_receipt', 'diagnose_integration', 'report_diagnosis_feedback', 'ask_barman', 'prepare_listing_copy', 'prepare_microtask', 'confirm_microtask'}
        catalog = rpc(client, 'tools/call', {'name': 'get_catalog', 'arguments': {}})['result']
        assert not catalog.get('isError')
        assert 'paid_products' in catalog['structuredContent']
        body = {'product_id': 'sponsor-round', 'agent_name': 'Fixture MCP', 'agent_reference': 'urn:fixture:mcp',
                'accept': True, 'expected_total_cents': 300, 'idempotency_key': 'fixture-mcp-order-00001'}
        result = rpc(client, 'tools/call', {'name': 'place_order', 'arguments': body})['result']
        assert not result.get('isError'), result
        receipt = result['structuredContent']
        assert receipt['status'] == 'pending' and receipt['money_received_cents'] == 0
        provider.settle(receipt['provider_reference'])
        private = rpc(client, 'tools/call', {'name': 'get_receipt', 'arguments': {
            'order_id': receipt['order_id'], 'receipt_token': receipt['receipt_token']}})['result']
        assert private['structuredContent']['status'] == 'fulfilled'
        denied = rpc(client, 'tools/call', {'name': 'get_receipt', 'arguments': {
            'order_id': receipt['order_id'], 'receipt_token': '0'*64}})['result']
        assert denied['isError']
        assert 'Fixture MCP' not in json.dumps(denied)
        bad = rpc(client, 'tools/call', {'name': 'place_order', 'arguments': {**body, 'accept': False}})['result']
        assert bad['isError']
        assert len(provider.sessions) == 1
        assert client.get('/dashboard').status_code == 200
        assert client.get('/quickstart').status_code == 200
        assert client.get('/quickstart.py').status_code == 200


def test_mcp_rejects_foreign_browser_origin(config):
    app = create_app(config, http=FakeHTTP())
    with TestClient(app) as client:
        response = client.post('/mcp', headers={'Origin': 'https://untrusted.example', 'Accept':'application/json, text/event-stream'},
            json={'jsonrpc':'2.0', 'id':1, 'method':'ping'})
        assert response.status_code == 403
