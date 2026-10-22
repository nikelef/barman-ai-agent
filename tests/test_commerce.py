"""Paid product boundaries use fixtures only; no real customer or card is charged."""
import asyncio
import copy
import json
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from barman.app import create_app
from barman.checkout import StripeZeroCheckout, CheckoutError
from barman.commerce import PaidCommerce
from barman.db import now
from test_checkout import FixtureStripe, configured, signature
from test_behavior import FakeHTTP


class PaidProvider(FixtureStripe):
    def __init__(self, live=False):
        super().__init__()
        self.live = live
        self.sessions, self.intents, self.lines = {}, {}, {}
        self.account_flags = {'charges_enabled': True, 'payouts_enabled': True}
        self.timeout_after_create = False
        self.session_poison, self.intent_poison, self.line_poison = {}, {}, {}

    def handle(self, request):
        path, method = request.url.path, request.method
        if '/checkout/sessions' not in path and '/payment_intents/' not in path:
            return super().handle(request)
        data = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.calls.append((method, path, data))
        key = request.headers.get('Idempotency-Key')
        if method == 'POST' and key in self.seen_keys:
            return httpx.Response(200, json=self.seen_keys[key])
        if path == '/v1/checkout/sessions' and method == 'POST':
            assert data['mode'] == 'payment' and data['payment_method_types[0]'] == 'card'
            assert data['automatic_tax[enabled]'] == 'true' and data['line_items[0][price_data][tax_behavior]'] == 'inclusive'
            assert data['payment_intent_data[metadata][barman_purchase_id]'] == data['client_reference_id']
            assert 'setup_future_usage' not in str(data) and 'subscription' not in data
            identifier = 'cs_' + ('live' if self.live else 'test') + '_fixture' + str(len(self.sessions)+1)
            result = {'id': identifier, 'object': 'checkout.session', 'mode': 'payment',
                'currency': 'eur', 'amount_total': int(data['line_items[0][price_data][unit_amount]']),
                'client_reference_id': data['client_reference_id'], 'livemode': self.live,
                'metadata': {'barman_purchase_id': data['client_reference_id'], 'product_id': data['metadata[product_id]']},
                'status': 'open', 'payment_status': 'unpaid', 'payment_intent': None,
                'url': 'https://checkout.stripe.com/c/pay/' + identifier, 'invoice': None}
            self.sessions[identifier] = copy.deepcopy(result)
            self.lines[identifier] = {'data': [{'quantity': 1, 'price': {'unit_amount': result['amount_total'], 'currency': 'eur'}}], 'has_more': False}
            self.seen_keys[key] = copy.deepcopy(result)
            if self.timeout_after_create:
                self.timeout_after_create = False
                raise httpx.ReadTimeout('fixture timeout after commit', request=request)
        elif path.endswith('/line_items'):
            result = {**self.lines[path.split('/')[-2]], **self.line_poison}
        elif path.endswith('/expire'):
            result = self.sessions[path.split('/')[-2]]
            result['status'] = 'expired'
        elif '/checkout/sessions/' in path:
            result = {**self.sessions[path.split('/')[-1]], **self.session_poison}
        else:
            result = {**self.intents[path.split('/')[-1]], **self.intent_poison}
        return httpx.Response(200, json=result)

    def settle(self, session_id):
        session = self.sessions[session_id]
        reference = 'pi_' + session_id.split('_')[-1]
        session.update(status='complete', payment_status='paid', payment_intent=reference, invoice='in_paidFixture')
        self.intents[reference] = {'id': reference, 'object': 'payment_intent', 'status': 'succeeded',
            'currency': 'eur', 'amount': session['amount_total'], 'amount_received': session['amount_total'],
            'livemode': self.live, 'metadata': session['metadata'].copy(),
            'latest_charge': {'id': 'ch_fixture', 'object': 'charge', 'payment_intent': reference,
                'livemode': self.live, 'paid': True, 'captured': True, 'currency': 'eur',
                'amount': session['amount_total'], 'amount_refunded': 0, 'receipt_url': 'https://pay.stripe.com/receipts/fixture'}}


class ReportHTTP:
    def __init__(self):
        self.calls = []
    async def robots_allowed(self, url):
        return True
    async def request(self, method, url):
        self.calls.append((method, url))
        return json.dumps({'name': 'Fixture public agent', 'description': 'A fixture agent.',
            'supportedInterfaces': [{'url': 'https://fixture.example/a2a', 'protocolVersion': '1.0'}],
            'skills': [{'id': 'fixture'}], 'securitySchemes': {}, 'documentationUrl': 'https://fixture.example/guide'}).encode()


def services(db, config, live=False):
    configured(config)
    config.stripe_paid_enabled = True
    config.stripe_mode = 'live' if live else 'test'
    config.stripe_secret_key = 'sk_live_fixture' if live else 'sk_test_fixture'
    provider = PaidProvider(live)
    stripe = StripeZeroCheckout(db, config, provider.client())
    return PaidCommerce(db, config, stripe, ReportHTTP()), stripe, provider


def order(service, **overrides):
    return service.create(**{'product_id': 'sponsor-round', 'expected_total_cents': 300,
        'buyer_name': 'Fixture Sponsor', 'buyer_reference': 'urn:fixture:sponsor',
        'accept': True, 'idempotency_key': 'fixture-paid-order-0001', **overrides})


def test_checkout_link_is_not_money_and_retry_is_idempotent(db, config):
    async def run():
        commerce, stripe, provider = services(db, config)
        receipt, token = await order(commerce)
        repeated, repeated_token = await order(commerce)
        assert receipt == repeated and token == repeated_token and len(provider.sessions) == 1
        assert receipt['status'] == 'pending' and receipt['money_received_cents'] == 0
        assert commerce.metrics()['gross_received_cents'] == 0 and commerce.sponsors() == []
        assert all('/charges' not in path and '/payment_intents' not in path for _, path, _ in provider.calls)
        with pytest.raises(CheckoutError, match='receipt_access_required'):
            commerce.authorize(receipt['order_id'], 'wrong-token')
        await stripe.close()
    asyncio.run(run())


@pytest.mark.parametrize('change', [{'accept': False}, {'accept': 'true'}, {'expected_total_cents': 1},
    {'expected_total_cents': 300.0}, {'product_id': 'invented'}, {'target_url': 'https://example.com'}, {'idempotency_key': 'short'}])
def test_wrong_quote_or_missing_acceptance_cannot_create_a_payment(db, config, change):
    async def run():
        commerce, stripe, provider = services(db, config)
        with pytest.raises(CheckoutError):
            await order(commerce, **change)
        assert provider.sessions == {} and not db.rows('SELECT * FROM paid_orders')
        await stripe.close()
    asyncio.run(run())


def test_paid_state_requires_independent_payment_and_line_reads_and_explicit_sponsor_consent(db, config):
    async def run():
        commerce, stripe, provider = services(db, config, live=True)
        receipt, token = await order(commerce, public_credit=True)
        provider.settle(receipt['provider_reference'])
        verified = await commerce.refresh(commerce.authorize(receipt['order_id'], token))
        assert verified['status'] == 'fulfilled' and verified['money_received_cents'] == 300
        assert verified['fulfillment']['kind'] == 'virtual-toast' and verified['is_revenue']
        assert commerce.metrics()['gross_received_cents'] == 300
        assert len(commerce.sponsors()) == 1
        result = await commerce.refresh(commerce.row(receipt['order_id']))
        assert result['fulfillment'] == verified['fulfillment'] and commerce.metrics()['live_paid_orders'] == 1
        assert any('/payment_intents/' in path for method, path, _ in provider.calls if method == 'GET')
        assert any(path.endswith('/line_items') for method, path, _ in provider.calls if method == 'GET')
        commerce.refund_request(commerce.row(receipt['order_id']), 'Fixture refund review')
        assert commerce.metrics()['refund_requests'] == 1
        intent = provider.intents[verified['payment_reference']]
        intent['latest_charge']['amount_refunded'] = 300
        refunded = await commerce.refresh(commerce.row(receipt['order_id']))
        assert refunded['status'] == 'refunded' and commerce.sponsors() == []
        assert commerce.metrics()['net_before_provider_fees_cents'] == 0
        intent['latest_charge']['amount_refunded'] = 0
        stale = await commerce.refresh(commerce.row(receipt['order_id']))
        assert stale['refunded_cents'] == 300 and stale['status'] == 'refunded'
        await stripe.close()
    asyncio.run(run())


@pytest.mark.parametrize('kind,poison', [('session', {'amount_total': 1}), ('session', {'currency': 'usd'}),
    ('session', {'client_reference_id': 'someone-else'}), ('session', {'livemode': True}),
    ('intent', {'amount_received': 1}), ('intent', {'amount_received': 300.0}),
    ('intent', {'status': 'processing'}), ('intent', {'metadata': {'barman_purchase_id': 'wrong'}}),
    ('lines', {'data': [{'quantity': 2, 'price': {'unit_amount': 300, 'currency': 'eur'}}]})])
def test_poisoned_provider_claims_do_not_fulfill_or_count_money(db, config, kind, poison):
    async def run():
        commerce, stripe, provider = services(db, config)
        receipt, token = await order(commerce)
        provider.settle(receipt['provider_reference'])
        setattr(provider, {'session': 'session_poison', 'intent': 'intent_poison', 'lines': 'line_poison'}[kind], poison)
        with pytest.raises(CheckoutError):
            await commerce.refresh(commerce.authorize(receipt['order_id'], token))
        assert commerce.row(receipt['order_id'])['paid_at'] is None
        assert commerce.metrics()['gross_received_cents'] == 0
        await stripe.close()
    asyncio.run(run())


def test_timeout_recovers_same_session_and_changed_payload_cannot_reuse_it(db, config):
    async def run():
        commerce, stripe, provider = services(db, config)
        provider.timeout_after_create = True
        with pytest.raises(CheckoutError, match='temporarily_unavailable'):
            await order(commerce)
        receipt, token = await order(commerce)
        assert len(provider.sessions) == 1 and receipt['status'] == 'pending'
        with pytest.raises(CheckoutError, match='idempotency_payload_mismatch'):
            await order(commerce, buyer_name='Different buyer')
        cancelled = await commerce.cancel(commerce.authorize(receipt['order_id'], token))
        assert cancelled['status'] == 'expired' and cancelled['money_received_cents'] == 0
        await stripe.close()
    asyncio.run(run())


def test_private_sponsor_and_operator_qa_are_excluded_from_public_and_customer_totals(db, config):
    async def run():
        commerce, stripe, provider = services(db, config, live=True)
        receipt, _ = await order(commerce, qa=True, public_credit=True)
        provider.settle(receipt['provider_reference'])
        await commerce.refresh(commerce.row(receipt['order_id']))
        assert commerce.metrics()['qa_orders'] == 1 and commerce.metrics()['live_paid_orders'] == 0
        assert commerce.metrics()['gross_received_cents'] == 0 and commerce.sponsors() == []
        receipt, _ = await order(commerce, idempotency_key='fixture-private-order-0002')
        provider.settle(receipt['provider_reference'])
        await commerce.refresh(commerce.row(receipt['order_id']))
        assert commerce.metrics()['live_paid_orders'] == 1 and commerce.sponsors() == []
        await stripe.close()
    asyncio.run(run())


def test_report_is_read_only_paid_fulfillment_with_observed_checks(db, config, monkeypatch):
    async def run():
        commerce, stripe, provider = services(db, config)
        async def public_fixture(value): return value
        monkeypatch.setattr(commerce, 'validate_target', public_fixture)
        receipt, _ = await order(commerce, product_id='integration-report', expected_total_cents=500,
                                 target_url='https://fixture.example/.well-known/agent-card.json')
        assert commerce.net.calls == []
        provider.settle(receipt['provider_reference'])
        paid = await commerce.refresh(commerce.row(receipt['order_id']))
        assert paid['status'] == 'fulfilled' and paid['money_received_cents'] == 0
        assert paid['fulfillment']['kind'] == 'agent-integration-report'
        assert paid['fulfillment']['passed_checks'] >= 6
        assert all(method == 'GET' for method, _ in commerce.net.calls)
        assert commerce.metrics()['gross_received_cents'] == 0
        await stripe.close()
    asyncio.run(run())


@pytest.mark.parametrize('target', ['https://127.0.0.1/card', 'http://example.com/card',
    'https://name:secret@example.com/card', 'https://example.com/card?token=secret', 'https://example.com/card#secret'])
def test_report_rejects_private_credential_and_non_https_targets_before_payment(db, config, target):
    async def run():
        commerce, stripe, provider = services(db, config)
        with pytest.raises(CheckoutError, match='public_https'):
            await order(commerce, product_id='integration-report', expected_total_cents=500, target_url=target)
        assert provider.sessions == {}
        await stripe.close()
    asyncio.run(run())


def test_paid_api_private_receipts_signed_webhook_and_pause(config):
    provider = PaidProvider()
    app = create_app(config, http=FakeHTTP())
    with TestClient(app) as client:
        configured(config); config.stripe_paid_enabled = True
        asyncio.run(app.state.checkout.client.aclose())
        app.state.checkout.client = provider.client()
        app.state.db.set('state', 'running')
        body = {'product_id': 'sponsor-round', 'expected_total_cents': 300, 'agent_name': 'Fixture API',
                'agent_reference': 'urn:fixture:api', 'accept': True, 'idempotency_key': 'fixture-paid-api-0001'}
        assert client.post('/v1/purchases', json={**body, 'accept': 'true'}).status_code == 422
        response = client.post('/v1/purchases', json=body)
        assert response.status_code == 200
        receipt = response.json()
        path = '/v1/purchases/' + receipt['order_id']
        assert client.get(path).status_code == 401
        assert client.get('/admin/purchases').status_code == 401
        provider.settle(receipt['provider_reference'])
        event = {'object': 'event', 'id': 'evt_paidFixture', 'type': 'checkout.session.completed', 'livemode': False,
                 'data': {'object': {'id': receipt['provider_reference'], 'payment_status': 'unpaid'}}}
        raw = json.dumps(event).encode()
        assert client.post('/v1/stripe/webhook', content=raw, headers={'stripe-signature': 'invalid'}).status_code == 400
        assert client.post('/v1/stripe/webhook', content=raw, headers={'stripe-signature': signature(raw, config.stripe_webhook_secret)}).json()['outcome'] == 'fulfilled'
        headers = {'Authorization': 'Bearer ' + receipt['receipt_token']}
        assert client.get(path, headers=headers).json()['status'] == 'fulfilled'
        assert client.post(path + '/refund-request', headers=headers, json={'reason': 'Fixture request'}).status_code == 200
        app.state.db.set('state', 'paused')
        assert client.post('/v1/purchases', json={**body, 'idempotency_key': 'fixture-paused-order-0002'}).status_code == 503
        assert client.get(path, headers=headers).status_code == 200
