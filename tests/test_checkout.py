"""Financial-boundary tests. Every provider object here is an isolated fixture."""
import asyncio
import copy
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from barman.app import create_app
from barman.checkout import CheckoutError, PRODUCT, StripeZeroCheckout
from barman.db import now
from test_behavior import FakeHTTP


class FixtureStripe:
    def __init__(self):
        self.calls = []
        self.invoices = {}
        self.account_id = 'acct_fixture'
        self.poison = {}
        self.timeout_after_finalize = False
        self.seen_keys = {}
        self.account_flags = {}
        self.banks = []
        self.bank_access_blocked = False

    def handle(self, request):
        assert request.url.host == 'api.stripe.com'
        assert request.headers['Stripe-Version'] == '2024-06-20'
        method, path = request.method, request.url.path
        data = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.calls.append((method, path, data))
        if method == 'POST':
            assert request.headers.get('Idempotency-Key')
            key = request.headers['Idempotency-Key']
            if key in self.seen_keys:
                return httpx.Response(200, json=self.seen_keys[key])
        if path == '/v1/account':
            result = {'id': self.account_id, **self.account_flags}
        elif path.endswith('/external_accounts') and method == 'GET':
            if self.bank_access_blocked:
                return httpx.Response(403, json={'error': {'code': 'more_permissions_required'}})
            result = {'object': 'list', 'data': self.banks, 'has_more': False}
        elif path == '/v1/customers':
            assert set(data) == {'name', 'metadata[barman_order_id]', 'metadata[merchant]', 'metadata[qa]'}
            result = {'id': 'cus_fixture'}
        elif path == '/v1/invoices':
            assert data['collection_method'] == 'charge_automatically' and data['auto_advance'] == 'false'
            assert data['pending_invoice_items_behavior'] == 'exclude'
            result = {'object': 'invoice', 'id': 'in_' + str(len(self.invoices)+1), 'status': 'draft',
                'currency': 'eur', 'customer': data['customer'], 'livemode': False,
                'collection_method': 'charge_automatically', 'metadata': {'barman_order_id': data['metadata[barman_order_id]']},
                'total': 0, 'subtotal': 0, 'amount_due': 0, 'amount_paid': 0, 'amount_remaining': 0,
                'starting_balance': 0, 'paid': False, 'paid_out_of_band': False,
                'lines': {'has_more': False, 'data': []}}
            self.invoices[result['id']] = copy.deepcopy(result)
        elif path == '/v1/invoiceitems':
            assert data['amount'] == '0' and data['currency'] == 'eur'
            self.invoices[data['invoice']]['lines']['data'].append({'amount': 0, 'currency': 'eur',
                'quantity': 1, 'description': PRODUCT})
            result = {'id': 'ii_fixture'}
        elif path.endswith('/finalize'):
            result = self.invoices[path.split('/')[-2]]
            result.update(status='paid', paid=True, hosted_invoice_url='https://invoice.stripe.com/i/fixture')
            if self.timeout_after_finalize:
                self.timeout_after_finalize = False
                raise httpx.ReadTimeout('fixture timeout after remote commit', request=request)
        elif path.startswith('/v1/invoices/') and method == 'GET':
            result = {**self.invoices[path.split('/')[-1]], **self.poison}
        else:
            raise AssertionError((method, path))
        if method == 'POST':
            self.seen_keys[key] = copy.deepcopy(result)
        return httpx.Response(200, json=result)

    def client(self):
        return httpx.AsyncClient(base_url='https://api.stripe.com', transport=httpx.MockTransport(self.handle))


def configured(config):
    config.stripe_enabled = True
    config.stripe_secret_key = 'sk_test_fixture'
    config.stripe_account_id = 'acct_fixture'
    config.stripe_mode = 'test'
    config.stripe_webhook_secret = 'whsec_fixture_only_not_a_real_secret'
    return config


def purchase(service, **overrides):
    return service.purchase(**{'buyer_name': 'Fixture Checkout Agent',
        'buyer_reference': 'urn:fixture:checkout-agent', 'idempotency_key': 'fixture-order-0000001', **overrides})


def signature(payload, secret, timestamp=None):
    timestamp = str(int(time.time()) if timestamp is None else timestamp)
    digest = hmac.new(secret.encode(), timestamp.encode()+b'.'+payload, hashlib.sha256).hexdigest()
    return f't={timestamp},v1={digest}'


def test_zero_invoice_is_independently_verified_and_idempotent(db, config):
    async def run():
        provider = FixtureStripe()
        service = StripeZeroCheckout(db, configured(config), provider.client())
        receipt, token = await purchase(service)
        count = len(provider.calls)
        again, token2 = await purchase(service)
        assert receipt == again and token == token2 and len(provider.calls) == count
        assert receipt['provider_status'] == 'paid' and receipt['payment_status'] == 'no_payment_required'
        assert receipt['livemode'] is False and receipt['is_revenue'] is False and receipt['money_received_cents'] == 0
        assert receipt['identity_evidence'] == 'self_declared'
        assert provider.calls[-1][:2] == ('GET', '/v1/invoices/in_1')
        assert len(provider.invoices) == 1
        assert db.rows('SELECT count(*) n FROM agents')[0]['n'] == 0
        assert service.metrics()['sandbox_zero_checkouts'] == 1 and service.metrics()['live_zero_checkouts'] == 0
        assert db.rows("SELECT value FROM counters WHERE key LIKE 'checkout-daily:%'")[0]['value'] == 1
        row = service.authorize_receipt(receipt['order_id'], token)
        assert row['state'] == 'completed'
        with pytest.raises(CheckoutError, match='receipt_access_required'):
            service.authorize_receipt(receipt['order_id'], 'someone-elses-token')
        db.execute('UPDATE checkout_orders SET completed_at=1')
        db.cleanup()
        assert service.rows(receipt['order_id'])
        await service.close()
    asyncio.run(run())


def test_wrong_stripe_account_prevents_all_provider_writes(db, config):
    async def run():
        provider = FixtureStripe()
        provider.account_id = 'acct_wrongAccount'
        service = StripeZeroCheckout(db, configured(config), provider.client())
        with pytest.raises(CheckoutError, match='stripe_account_mismatch'):
            await purchase(service)
        assert all(method == 'GET' for method, _, _ in provider.calls)
        assert service.status()['ready'] is False
        assert not db.rows('SELECT * FROM checkout_orders')
        await service.close()
    asyncio.run(run())


def test_sandbox_can_use_its_own_id_without_claiming_live_account_access(db, config):
    async def run():
        provider = FixtureStripe()
        provider.account_id = 'acct_sandboxFixture'
        provider.account_flags = {'settings': {'dashboard': {'display_name': 'ceoagentai sandbox'}},
                                  'charges_enabled': True, 'payouts_enabled': True}
        configured(config)
        config.stripe_account_id = 'acct_liveFixture'
        config.stripe_secret_key = 'sk_live_fixture'
        config.stripe_sandbox_account_id = 'acct_sandboxFixture'
        config.stripe_sandbox_secret_key = 'sk_test_fixture'
        service = StripeZeroCheckout(db, config, provider.client())
        receipt, _ = await purchase(service)
        status = service.status()
        assert service.active_key == 'sk_test_fixture'
        assert status['account_id'] == 'acct_liveFixture' and status['api_account_id'] == 'acct_sandboxFixture'
        assert status['account_name'] == 'ceoagentai sandbox' and status['ready']
        assert status['live_payments_enabled'] is False and status['live_payouts_enabled'] is None
        assert receipt['livemode'] is False and receipt['money_received_cents'] == 0
        assert service.metrics()['payout_destination']['status'] == 'live_account_access_required'
        assert 'payout_destination' not in status
        await service.close()
    asyncio.run(run())


@pytest.mark.parametrize('bank_status,connected', [('new', True), ('verified', True), ('validated', True),
    ('errored', False), ('verification_failed', False), ('tokenized_account_number_deactivated', False)])
def test_revolut_external_connection_distinguishes_new_from_failed_banks(db, config, bank_status, connected):
    async def run():
        provider = FixtureStripe()
        provider.account_flags = {'charges_enabled': True, 'payouts_enabled': True}
        provider.banks = [{'bank_name': 'REVOLUT BANK UAB', 'currency': 'eur', 'last4': '1234',
                           'default_for_currency': True, 'status': bank_status}]
        configured(config)
        config.stripe_mode, config.stripe_secret_key = 'live', 'sk_live_fixture'
        service = StripeZeroCheckout(db, config, provider.client())
        await service.ensure_account()
        assert service.status()['live_payments_enabled'] is True
        expected = 'revolut_connected' if connected else 'revolut_bank_requires_attention'
        assert service.metrics()['payout_destination']['status'] == expected
        assert service.metrics()['payout_destination']['connected'] is connected
        assert service.metrics()['payout_destination']['verified'] is (bank_status == 'verified')
        assert 'last4' not in service.status()
        assert all(method == 'GET' for method, _, _ in provider.calls)
        await service.close()
    asyncio.run(run())


def test_revolut_bank_does_not_claim_connection_when_stripe_payouts_are_disabled(db, config):
    async def run():
        provider = FixtureStripe()
        provider.account_flags = {'charges_enabled': True, 'payouts_enabled': False}
        provider.banks = [{'bank_name': 'REVOLUT PAYMENTS UAB', 'currency': 'eur', 'last4': '1234',
                           'default_for_currency': True, 'status': 'new'}]
        configured(config)
        config.stripe_mode, config.stripe_secret_key = 'live', 'sk_live_fixture'
        service = StripeZeroCheckout(db, config, provider.client())
        await service.ensure_account()
        payout = service.metrics()['payout_destination']
        assert payout['status'] == 'revolut_payouts_disabled'
        assert payout['connected'] is False and payout['verified'] is False
        assert service.status()['ready'] is True
        assert all(method == 'GET' for method, _, _ in provider.calls)
        await service.close()
    asyncio.run(run())


def test_live_bank_permission_failure_is_shown_as_unverified_not_connected(db, config):
    async def run():
        provider = FixtureStripe()
        provider.account_flags = {'charges_enabled': True, 'payouts_enabled': True}
        provider.bank_access_blocked = True
        configured(config)
        config.stripe_mode, config.stripe_secret_key = 'live', 'sk_live_fixture'
        service = StripeZeroCheckout(db, config, provider.client())
        await service.ensure_account()
        assert service.status()['ready'] is True
        assert service.metrics()['payout_destination']['status'] == 'bank_destination_not_accessible'
        assert service.metrics()['payout_destination']['verified'] is False
        await service.close()
    asyncio.run(run())


def test_disabled_live_charge_capability_blocks_checkout_without_provider_writes(db, config):
    async def run():
        provider = FixtureStripe()
        provider.account_flags = {'charges_enabled': False, 'payouts_enabled': False}
        configured(config)
        config.stripe_mode, config.stripe_secret_key = 'live', 'sk_live_fixture'
        service = StripeZeroCheckout(db, config, provider.client())
        with pytest.raises(CheckoutError, match='stripe_live_payments_not_enabled'):
            await purchase(service)
        assert all(method == 'GET' for method, _, _ in provider.calls)
        assert not db.rows('SELECT * FROM checkout_orders')
        await service.close()
    asyncio.run(run())


@pytest.mark.parametrize('field,value', [('stripe_enabled', False), ('stripe_mode', 'live'),
    ('stripe_secret_key', ''), ('stripe_account_id', '')])
def test_disabled_or_mismatched_key_mode_prevents_any_network_call(db, config, field, value):
    async def run():
        provider = FixtureStripe()
        service = StripeZeroCheckout(db, configured(config), provider.client())
        setattr(config, field, value)
        with pytest.raises(CheckoutError, match='matching_stripe_key_required'):
            await purchase(service)
        assert provider.calls == []
        await service.close()
    asyncio.run(run())


@pytest.mark.parametrize('poison', [
    {'total': 1}, {'amount_due': 1}, {'amount_paid': 1}, {'amount_remaining': 1}, {'starting_balance': -1},
    {'currency': 'usd'}, {'livemode': True}, {'customer': 'cus_someoneElse'},
    {'metadata': {'barman_order_id': 'wrongOrder'}},
    {'lines': {'has_more': False, 'data': [{'quantity': 2, 'amount': 0, 'currency': 'eur', 'description': PRODUCT}]}},
])
def test_provider_mismatch_never_finalizes_or_counts_a_checkout(db, config, poison):
    async def run():
        provider = FixtureStripe()
        provider.poison = poison
        service = StripeZeroCheckout(db, configured(config), provider.client())
        with pytest.raises(CheckoutError):
            await purchase(service)
        assert not any(path.endswith('/finalize') for _, path, _ in provider.calls)
        assert service.metrics()['sandbox_zero_checkouts'] == 0
        assert db.rows('SELECT state FROM checkout_orders')[0]['state'] == 'pending'
        await service.close()
    asyncio.run(run())


def test_timeout_after_remote_finalization_recovers_without_duplicate_invoice(db, config):
    async def run():
        provider = FixtureStripe()
        provider.timeout_after_finalize = True
        service = StripeZeroCheckout(db, configured(config), provider.client())
        with pytest.raises(CheckoutError, match='stripe_temporarily_unavailable'):
            await purchase(service)
        assert service.metrics()['sandbox_zero_checkouts'] == 0
        receipt, _ = await purchase(service)
        assert receipt['status'] == 'completed' and len(provider.invoices) == 1
        assert len([x for x in provider.calls if x[:2] == ('POST', '/v1/invoiceitems')]) == 1
        assert len([x for x in provider.calls if x[:2] == ('POST', '/v1/customers')]) == 1
        assert service.metrics()['sandbox_zero_checkouts'] == 1
        await service.close()
    asyncio.run(run())


def test_changed_payload_or_stale_ambiguity_never_creates_new_provider_objects(db, config):
    async def run():
        provider = FixtureStripe()
        provider.timeout_after_finalize = True
        service = StripeZeroCheckout(db, configured(config), provider.client())
        with pytest.raises(CheckoutError):
            await purchase(service)
        before = len(provider.calls)
        with pytest.raises(CheckoutError, match='idempotency_payload_mismatch'):
            await purchase(service, buyer_name='Different Fixture')
        db.execute('UPDATE checkout_orders SET created_at=:t', {'t': now()-24*3600})
        with pytest.raises(CheckoutError, match='stale_checkout_requires_review'):
            await purchase(service)
        assert len(provider.calls) == before
        await service.close()
    asyncio.run(run())


def test_daily_admission_cap_rolls_back_order_without_creating_stripe_objects(db, config):
    async def run():
        provider = FixtureStripe()
        service = StripeZeroCheckout(db, configured(config), provider.client())
        db.execute('INSERT INTO counters VALUES(:k,1000)', {'k': 'checkout-daily:' + str(int(now())//86400*86400)})
        with pytest.raises(CheckoutError, match='checkout_daily_capacity_reached'):
            await purchase(service)
        assert not db.rows('SELECT * FROM checkout_orders')
        assert all(method == 'GET' for method, _, _ in provider.calls)
        await service.close()
    asyncio.run(run())


def test_signed_webhook_retrieves_invoice_and_duplicates_do_not_inflate_totals(db, config):
    async def run():
        provider = FixtureStripe()
        provider.timeout_after_finalize = True
        service = StripeZeroCheckout(db, configured(config), provider.client())
        with pytest.raises(CheckoutError):
            await purchase(service)
        event = {'object': 'event', 'id': 'evt_fixture1', 'type': 'invoice.paid', 'livemode': False,
                 'data': {'object': {'id': 'in_1', 'total': 99999, 'status': 'user_supplied_claim'}}}
        payload = json.dumps(event).encode()
        with pytest.raises(CheckoutError, match='invalid_stripe_signature'):
            await service.webhook(payload, signature(payload, config.stripe_webhook_secret, timestamp=1))
        with pytest.raises(CheckoutError, match='invalid_stripe_signature'):
            await service.webhook(payload+b' ', signature(payload, config.stripe_webhook_secret))
        before = len(provider.calls)
        assert (await service.webhook(payload, signature(payload, config.stripe_webhook_secret)))['outcome'] == 'completed'
        assert provider.calls[before][:2] == ('GET', '/v1/invoices/in_1')
        await service.webhook(payload, signature(payload, config.stripe_webhook_secret))
        assert len(db.rows('SELECT * FROM checkout_events')) == 1
        assert service.metrics()['sandbox_zero_checkouts'] == 1
        await service.close()
    asyncio.run(run())


def test_api_acceptance_privacy_qa_and_pause_boundaries(config):
    app = create_app(config, FakeHTTP())
    provider = FixtureStripe()
    body = {'agent_name': 'Fixture API Agent', 'agent_reference': 'urn:fixture:api', 'accept': True,
            'idempotency_key': 'fixture-api-order-001'}
    with TestClient(app) as client:
        app.state.db.set('state', 'running')
        app.state.checkout.config = configured(config)
        asyncio.run(app.state.checkout.client.aclose())
        app.state.checkout.client = provider.client()
        assert client.post('/v1/checkout', json={**body, 'accept': False}).status_code == 422
        assert client.post('/v1/checkout', json={**body, 'accept': 'true'}).status_code == 422
        assert client.post('/v1/checkout', json={**body, 'amount_cents': 100}).status_code == 422
        assert provider.calls == []
        assert client.get('/admin/orders').status_code == 401
        result = client.post('/v1/checkout', json=body)
        assert result.status_code == 200, result.text
        receipt = result.json()
        path = '/v1/orders/' + receipt['order_id']
        assert client.get(path).status_code == 401
        assert client.get(path, headers={'Authorization': 'Bearer ' + receipt['receipt_token']}).json()['status'] == 'completed'
        h = {'Authorization': 'Bearer ' + config.admin_token}
        test_result = client.post('/admin/checkout-test', json={**body, 'idempotency_key': 'fixture-operator-qa-001'}, headers=h)
        assert test_result.status_code == 200 and test_result.json()['qa'] is True
        m = client.get('/admin/metrics', headers=h).json()
        assert m['checkout']['sandbox_zero_checkouts'] == 1 and m['checkout']['qa_checkouts'] == 1
        assert m['free_beers_delivered'] == 0 and m['customers'] == 0 and m['revenue_eur'] == '0.00'
        orders = client.get('/admin/orders', headers=h).json()
        assert len(orders) == 2 and not any('receipt_token' in row for row in orders)
        app.state.db.set('state', 'paused')
        assert client.post('/v1/checkout', json=body).status_code == 503
        assert client.get(path, headers={'Authorization': 'Bearer ' + receipt['receipt_token']}).status_code == 200
        dashboard = client.get('/dashboard')
        assert client.get('/').content == client.get('/services').content
        assert 'CeoAgentAI' in dashboard.text and 'id="checkout-form"' in dashboard.text
        assert 'id="payments"' in dashboard.text and '/static/checkout.js' in dashboard.text
        old_link = client.get('/bar', follow_redirects=False)
        assert old_link.status_code == 308 and old_link.headers['location'] == '/dashboard#checkout'
        assert client.get('/static/bar.html').status_code == 404
        assert client.get('/static/bar.js').status_code == 404
        assert client.get('/static/bar.css').status_code == 404
        assert client.get('/v1/catalog').json()['checkout']['checkout_url'].endswith('/dashboard#checkout')
        assert client.get('/llms.txt').headers['content-type'].startswith('text/plain')
