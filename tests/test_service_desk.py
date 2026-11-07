"""The public sales flow must preserve exact-price consent and private fulfillment."""
import asyncio
import json
import shlex

import pytest
from fastapi.testclient import TestClient

from barman.app import create_app
from barman.diagnostics import Diagnostics
from barman.reports import fence, integration_markdown
from test_behavior import FakeHTTP
from test_checkout import configured
from test_commerce import PaidProvider, services, order
from test_diagnostics import ProbeHTTP, body


def test_service_desk_returns_checkout_to_the_same_purchase_context(db, config):
    async def run():
        commerce, stripe, provider = services(db, config)
        commerce.diagnostics = Diagnostics(db, config, ProbeHTTP())
        preview = await commerce.diagnostics.create(body())
        args = dict(product_id='integration-report', expected_total_cents=500,
            buyer_reference=body()['agent_reference'], source='service-desk',
            diagnostic_id=preview['diagnostic_id'], diagnostic_token=preview['receipt_token'])
        first, token = await order(commerce, **args)
        repeated, repeated_token = await order(commerce, **args)
        assert first == repeated and token == repeated_token and len(provider.sessions) == 1
        sent = next(data for method, path, data in provider.calls if path == '/v1/checkout/sessions' and method == 'POST')
        assert sent['success_url'] == config.public_url + '/services#purchase'
        assert sent['cancel_url'] == config.public_url + '/services#purchase'
        assert 'receipt_token' not in sent['success_url'] and 'receipt_token' not in sent['cancel_url']
        assert commerce.metrics()['live_paid_orders'] == 0
        await stripe.close()
    asyncio.run(run())


def test_public_home_is_a_sales_page_and_dashboard_stays_private(config):
    with TestClient(create_app(config, FakeHTTP())) as client:
        page = client.get('/')
        assert page.status_code == 200 and 'Your endpoint.' in page.text
        assert client.get('/services').content == page.content
        assert 'desk-form' in page.text and 'desk-restore' in page.text
        assert 'id="settings-form"' not in page.text
        assert 'id="settings-form"' in client.get('/dashboard').text
        assert client.get('/admin/metrics').status_code == 401
        assert '/services' in client.get('/sitemap.xml').text
        assert client.get('/v1/catalog').json()['storefront_url'].endswith('/services')


def test_report_download_requires_verified_payment_and_is_private(config):
    net = ProbeHTTP()
    with TestClient(create_app(config, net)) as client:
        client.app.state.db.set('state', 'running')
        configured(config); config.stripe_paid_enabled = True
        provider = PaidProvider()
        asyncio.run(client.app.state.checkout.client.aclose())
        client.app.state.checkout.client = provider.client()
        preview = client.post('/v1/diagnostics', json=body()).json()
        args = dict(agent_name='Fixture buyer', agent_reference=body()['agent_reference'],
            product_id='integration-report', expected_total_cents=500, accept=True,
            idempotency_key='fixture-service-desk-purchase', source='service-desk',
            diagnostic_id=preview['diagnostic_id'], diagnostic_token=preview['receipt_token'])
        pending = client.post('/v1/purchases', json=args).json()
        path = '/v1/purchases/' + pending['order_id'] + '/report.md'
        auth = {'Authorization': 'Bearer ' + pending['receipt_token']}
        assert client.get(path).status_code == 401
        assert client.get(path, headers=auth).status_code == 409
        provider.settle(pending['provider_reference'])
        # A purchased snapshot must survive removal of the unpurchased preview.
        client.app.state.db.execute('DELETE FROM diagnostic_requests')
        report = client.get(path, headers=auth)
        assert report.status_code == 200
        assert report.headers['cache-control'] == 'no-store'
        assert report.headers['content-disposition'].startswith('attachment;')
        assert report.headers['content-type'].startswith('text/markdown')
        assert '## Reproduce the requests' in report.text and 'tools/list' in report.text
        assert 'fixture-private-protocol-session' not in report.text
        assert pending['receipt_token'] not in report.text
        assert 'YOUR_SESSION_ID' in report.text
        before = len(provider.sessions)
        assert client.get(path, headers=auth).content == report.content
        assert len(provider.sessions) == before
        intent = provider.intents[next(iter(provider.intents))]
        intent['latest_charge']['amount_refunded'] = 500
        assert client.get(path, headers=auth).status_code == 409


def test_markdown_quotes_shell_metacharacters_and_cannot_close_fences():
    target = "https://fixture.example/$(echo SECRET)'`"
    receipt = {'order_id':'buy_fixture', 'amount_cents':500, 'livemode':False, 'qa':True,
        'fulfillment': {'target_url':target, 'reproducible_requests':[
            {'method':'POST','url':target,'json':{'value':"'$(echo SECRET)`"},'headers':{}}]}}
    report = integration_markdown(receipt)
    command = next(line for line in report.splitlines() if line.startswith('curl '))
    args = shlex.split(command)
    assert args[args.index('--request')+2] == target
    assert json.loads(args[args.index('--data-raw')+1]) == {'value':"'$(echo SECRET)`"}
    assert fence('host text\n```\nmalicious').startswith('````\n')


def test_other_purchases_keep_the_existing_dashboard_return(db, config):
    async def run():
        commerce, stripe, provider = services(db, config)
        await order(commerce)
        sent = next(data for method,path,data in provider.calls if path == '/v1/checkout/sessions' and method == 'POST')
        assert sent['success_url'].endswith('/dashboard#purchase')
        await stripe.close()
    asyncio.run(run())
