"""No live money: adversarial receipts, replay, proof binding and prepared work."""
import asyncio
import copy
import json
import time
import uuid

from eth_account import Account
from eth_account.messages import encode_defunct
from eth_utils import keccak
from fastapi.testclient import TestClient
import httpx
import pytest

from barman.app import create_app
from barman.checkout import CheckoutError
from barman.db import Database
from barman.micro import BaseVerifier, MicroDesk, RPC_URLS, TRANSFER, USDC, json_report
from test_behavior import FakeHTTP
from test_mcp import rpc

SELLER = '0x'+'22'*20
TX = '0x'+'12'*32
BLOCK = '0x'+'ab'*32


class Chain:
    def __init__(self, payer, amount=10000):
        self.chain = '0x2105'
        self.safe_height = 110
        self.block_hash = BLOCK
        self.timestamp = int(time.time())+1
        self.outage = False
        self.disagree = False
        self.methods = []
        self.receipt = {'transactionHash': TX, 'status': '0x1', 'blockNumber': '0x64', 'blockHash': BLOCK,
            'logs': [{'address': USDC, 'topics': [TRANSFER, '0x'+'0'*24+payer.address[2:].lower(), '0x'+'0'*24+SELLER[2:]],
                'data': '0x'+f'{amount:064x}', 'logIndex': '0x0', 'transactionHash': TX,
                'blockHash': BLOCK, 'blockNumber': '0x64', 'removed': False}]}

    def handle(self, request):
        assert str(request.url) in RPC_URLS
        payload = json.loads(request.content)
        method, params = payload['method'], payload['params']
        self.methods.append(method)
        assert method in {'eth_chainId', 'eth_getTransactionReceipt', 'eth_getBlockByNumber'}, 'A write RPC was attempted'
        if self.outage:
            return httpx.Response(503)
        if method == 'eth_chainId':
            value = self.chain
        elif method == 'eth_getTransactionReceipt':
            assert params == [TX]
            value = self.receipt
        elif params == ['safe', False]:
            value = {'number': hex(self.safe_height), 'hash': '0x'+'cd'*32, 'timestamp': hex(self.timestamp+50)}
        else:
            assert params == ['0x64', False]
            value = {'number': '0x64', 'hash': self.block_hash, 'timestamp': hex(self.timestamp +
                (1 if self.disagree and str(request.url) == RPC_URLS[1] else 0))}
        return httpx.Response(200, json={'jsonrpc': '2.0', 'id': 1, 'result': value})


def service(db, config):
    config.micro_pay_to = SELLER
    db.set('state', 'running')
    payer = Account.create()
    chain = Chain(payer)
    verifier = BaseVerifier(httpx.AsyncClient(transport=httpx.MockTransport(chain.handle)))
    return MicroDesk(db, config, FakeHTTP(), verifier), payer, chain


def brief(payer, **changes):
    return dict(product_id='json-check', payer_address=payer.address, expected_total_usdc='0.01',
        accept_price=True, idempotency_key='micro-fixture-'+uuid.uuid4().hex,
        json_text='{"quantity":true}', json_schema={'type': 'object',
            'properties': {'quantity': {'type': 'integer', 'minimum': 1}}, 'required': ['quantity']}, **changes)


def signed(desk, row, payer, transaction=TX):
    message = desk.receipt(row)['claim_message_template'].replace('TRANSACTION_HASH', transaction.lower())
    signature = payer.sign_message(encode_defunct(text=message)).signature.hex()
    return {'transaction_hash': transaction, 'payer_signature': '0x'+signature.removeprefix('0x')}


def test_contract_is_not_python_truthiness_or_duplicate_last_wins():
    schema = {'type': 'object', 'properties': {'quantity': {'type': 'integer'}}, 'required': ['quantity']}
    assert json_report('{"quantity":true}', schema)['issues'][0]['rule'] == 'type'
    assert not json_report('{"quantity":1,"quantity":2}', schema)['passes_contract']
    assert json_report('{"quantity":1}', schema)['passes_contract']
    assert not json_report('{"quantity":', schema)['syntax_valid']
    assert not json_report('{"quantity":NaN}', schema)['syntax_valid']
    assert not json_report('{"quantity":1e400}', schema)['syntax_valid']


@pytest.mark.parametrize('schema', [{'$ref': 'https://private.invalid/schema'}, {'pattern': '(a+)+$'},
    {'oneOf': [True, False]}, {'properties': {'name': {'format': 'email'}}}, {'$ref': '#'}])
def test_schema_subset_refuses_network_regex_and_unbounded_combinators(schema):
    with pytest.raises(CheckoutError, match='unsupported_or_invalid_bounded_json_schema'):
        json_report('{}', schema)


def test_prepare_is_private_idempotent_and_never_an_earning(db, config):
    desk, payer, chain = service(db, config)
    request = brief(payer)
    quote = asyncio.run(desk.prepare(request))
    assert quote['result'] is None and not quote['payment_confirmed']
    assert 'TRANSACTION_HASH' in quote['claim_message_template']
    assert asyncio.run(desk.prepare(request)) == quote
    assert not chain.methods
    assert desk.metrics()['paid_orders'] == 0 and desk.metrics()['received_usdc'] == '0'
    with pytest.raises(CheckoutError, match='micro_private_receipt_required'):
        desk.authorize(quote['quote_id'], '')
    request['json_text'] = '{}'
    with pytest.raises(CheckoutError, match='micro_idempotency_payload_mismatch'):
        asyncio.run(desk.prepare(request))


def test_exact_transfer_and_signature_release_saved_result_once_even_after_restart(db, config):
    desk, payer, chain = service(db, config)
    quote = asyncio.run(desk.prepare(brief(payer)))
    row = desk.authorize(quote['quote_id'], quote['receipt_token'])
    result = asyncio.run(desk.confirm(row, signed(desk, row, payer)))
    assert result['payment_confirmed'] and result['result']['issues'][0]['rule'] == 'type'
    assert result['report_sha256'] == quote['report_sha256']
    assert result['proof']['independent_rpc_sources'] == list(RPC_URLS)
    assert desk.metrics()['paid_orders'] == 1 and desk.metrics()['received_usdc'] == '0.01'
    restored = Database(config)
    try:
        new = MicroDesk(restored, config, FakeHTTP(), desk.verifier)
        same = asyncio.run(new.confirm(new.row(row['id']), signed(desk, row, payer)))
        assert same == result and new.metrics()['distinct_payers'] == 1
    finally:
        restored.engine.dispose()
    db.set('state', 'running')
    assert set(chain.methods) == {'eth_chainId', 'eth_getTransactionReceipt', 'eth_getBlockByNumber'}
    second = asyncio.run(desk.prepare(brief(payer)))
    row2 = desk.row(second['quote_id'])
    with pytest.raises(CheckoutError, match='micro_transaction_already_used'):
        asyncio.run(desk.confirm(row2, signed(desk, row2, payer)))
    assert desk.metrics()['paid_orders'] == 1


def test_stolen_transaction_or_signature_for_another_quote_cannot_claim(db, config):
    desk, payer, chain = service(db, config)
    quote = asyncio.run(desk.prepare(brief(payer)))
    row = desk.row(quote['quote_id'])
    with pytest.raises(CheckoutError, match='micro_payer_receipt_signature_required'):
        asyncio.run(desk.confirm(row, signed(desk, row, Account.create())))
    other = asyncio.run(desk.prepare(brief(payer)))
    with pytest.raises(CheckoutError, match='micro_payer_receipt_signature_required'):
        asyncio.run(desk.confirm(desk.row(other['quote_id']), signed(desk, row, payer)))
    with pytest.raises(CheckoutError, match='micro_payer_receipt_signature_required'):
        asyncio.run(desk.confirm(row, {'transaction_hash': TX, 'payer_signature': '0x'+'00'*65}))
    assert not chain.methods and desk.metrics()['paid_orders'] == 0


@pytest.mark.parametrize('defect', ['wrong_chain', 'failed_tx', 'wrong_token', 'wrong_payer', 'wrong_recipient',
    'wrong_amount', 'removed', 'duplicate_event', 'wrong_block', 'old_transfer', 'late_transfer', 'unsafe', 'disagree', 'outage'])
def test_invalid_or_unavailable_chain_proof_never_releases_work(db, config, defect):
    desk, payer, chain = service(db, config)
    quote = asyncio.run(desk.prepare(brief(payer)))
    row = desk.row(quote['quote_id'])
    log = chain.receipt['logs'][0]
    if defect == 'wrong_chain': chain.chain = '0x2106'
    if defect == 'failed_tx': chain.receipt['status'] = '0x0'
    if defect == 'wrong_token': log['address'] = '0x'+'99'*20
    if defect == 'wrong_payer': log['topics'][1] = '0x'+'0'*24+'33'*20
    if defect == 'wrong_recipient': log['topics'][2] = '0x'+'0'*24+'33'*20
    if defect == 'wrong_amount': log['data'] = '0x'+f'{9999:064x}'
    if defect == 'removed': log['removed'] = True
    if defect == 'duplicate_event': chain.receipt['logs'].append(copy.deepcopy(log))
    if defect == 'wrong_block': chain.block_hash = '0x'+'66'*32
    if defect == 'old_transfer': chain.timestamp = int(row['created_at'])-1
    if defect == 'late_transfer': chain.timestamp = int(row['expires_at'])+1
    if defect == 'unsafe': chain.safe_height = 99
    if defect == 'disagree': chain.disagree = True
    if defect == 'outage': chain.outage = True
    with pytest.raises(CheckoutError):
        asyncio.run(desk.confirm(row, signed(desk, row, payer)))
    assert desk.receipt(desk.row(row['id']))['result'] is None
    assert desk.metrics()['paid_orders'] == 0


def test_payment_made_in_window_can_be_claimed_after_quote_deadline(db, config):
    desk, payer, chain = service(db, config)
    quote = asyncio.run(desk.prepare(brief(payer)))
    old = time.time()-3600
    db.execute('UPDATE micro_orders SET created_at=:created,expires_at=:expires WHERE id=:id',
        {'created': old, 'expires': old+1800, 'id': quote['quote_id']})
    row = desk.row(quote['quote_id'])
    chain.timestamp = int(old)+60
    result = asyncio.run(desk.confirm(row, signed(desk, row, payer)))
    assert result['payment_confirmed']


def test_qa_and_self_payments_are_not_sales(db, config):
    desk, payer, chain = service(db, config)
    request = brief(payer)
    request['payer_address'] = SELLER
    with pytest.raises(CheckoutError, match='micro_distinct_payer_required'):
        asyncio.run(desk.prepare(request))
    qa = asyncio.run(desk.prepare(brief(payer), qa=True))
    row = desk.row(qa['quote_id'])
    assert qa['result'] and qa['qa'] and not qa['payment_confirmed']
    with pytest.raises(CheckoutError, match='micro_qa_never_accepts_live_payments'):
        asyncio.run(desk.confirm(row, signed(desk, row, payer)))
    assert desk.metrics()['qa_quotes'] == 1 and desk.metrics()['received_usdc'] == '0'


def test_exact_price_pause_probe_consent_and_network_restrictions(db, config):
    desk, payer, _ = service(db, config)
    data = brief(payer)
    data['expected_total_usdc'] = '0.05'
    with pytest.raises(CheckoutError, match='micro_exact_price_acceptance_required'):
        asyncio.run(desk.prepare(data))
    db.set('micro_enabled', False)
    with pytest.raises(CheckoutError, match='micro_offers_unavailable'):
        asyncio.run(desk.prepare(brief(payer)))
    db.set('micro_enabled', True)
    data = dict(product_id='link-check', payer_address=payer.address, expected_total_usdc='0.05',
        accept_price=True, idempotency_key='fixture-link-check-0001', urls=['https://example.org/'])
    with pytest.raises(CheckoutError, match='micro_explicit_public_probe_permission_required'):
        asyncio.run(desk.prepare(data))
    data.update(allow_public_probe=True, urls=['https://example.org/?key=secret'])
    with pytest.raises(CheckoutError, match='micro_public_https_urls_without_queries_required'):
        asyncio.run(desk.prepare(data))


def test_public_link_check_is_bounded_get_only_and_reports_redirect(db, config):
    desk, payer, _ = service(db, config)
    class Probe:
        calls = []
        async def robots_allowed(self, url): return True
        async def inspect(self, url, body=None, headers=None):
            assert body is None
            self.calls.append(url)
            return {'status': 302, 'body': b'example', 'media_type': 'text/html'}
    desk.net = Probe()
    q = asyncio.run(desk.prepare(dict(product_id='link-check', payer_address=payer.address,
        expected_total_usdc='0.05', accept_price=True, idempotency_key='fixture-link-check-0002',
        urls=['https://example.org/'], allow_public_probe=True), qa=True))
    assert q['result']['observations'][0]['redirect_reported']
    assert desk.net.calls == ['https://example.org/']


def test_rest_mcp_catalog_capabilities_and_private_qa(config):
    config.micro_pay_to = SELLER
    payer = Account.create()
    app = create_app(config, FakeHTTP())
    with TestClient(app) as client:
        app.state.db.set('state', 'running')
        assert client.get('/v1/catalog').json()['microservices']['available']
        assert client.get('/microservices').status_code == 200
        assert 'agent-microservices' in {x['id'] for x in client.get('/.well-known/agent-card.json').json()['skills']}
        assert client.post('/admin/microtasks', json=brief(payer)).status_code == 401
        q = client.post('/admin/microtasks', json=brief(payer), headers={'Authorization': 'Bearer '+config.admin_token}).json()
        assert q['qa'] and q['result'] and not q['payment_confirmed']
        assert client.get('/v1/microtasks/'+q['quote_id']).status_code == 401
        names = {x['name'] for x in rpc(client, 'tools/list')['result']['tools']}
        assert {'prepare_microtask', 'confirm_microtask'} <= names
        r = rpc(client, 'tools/call', {'name': 'prepare_microtask', 'arguments': brief(payer)})
        assert not r.get('isError')
        value = r['result']['structuredContent']
        assert value['result'] is None and not value['payment_confirmed']
        report = rpc(client, 'tools/call', {'name': 'get_receipt', 'arguments': {
            'order_id': value['quote_id'], 'receipt_token': value['receipt_token']}})
        assert not report.get('isError') and report['result']['structuredContent']['state'] == 'prepared'
        assert client.get('/admin/microtasks', headers={'Authorization': 'Bearer '+config.admin_token}).json()['paid_orders'] == 0


def test_transfer_event_signature_matches_keccak_standard():
    assert TRANSFER == '0x'+keccak(text='Transfer(address,address,uint256)').hex()


def test_micro_conversation_route_is_not_overwritten_by_an_old_eur_cart():
    from barman.conversation import contextual_reply, add_selection
    result = contextual_reply('How do I pay for a JSON contract check in USDC?', selected=['sponsor-round'])
    add_selection(result, 'How do I pay for a JSON contract check in USDC?', ['sponsor-round'])
    assert result['next_steps'][0]['url'] == '/microservices'
    assert '0.01 USDC' in result['reply'] and not result['selection']['payment_authorized']
