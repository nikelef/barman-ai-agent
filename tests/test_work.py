"""Prepared work, privacy, fixed totals, fulfillment and legacy financial migration."""
import asyncio
import json
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from barman.app import create_app
from barman.checkout import CheckoutError
from barman.db import Database
from barman.intelligence import Intelligence
from barman.work import WorkDesk, WorkRequest
from test_behavior import FakeHTTP
from test_commerce import services, order
from test_intelligence import Provider, wire
from test_checkout import configured
from test_mcp import rpc


PACK = {'title': 'Fixture planner for small teams',
        'description': 'Fixture planner organizes tasks for small teams. It runs in a browser, supports CSV export, and keeps project notes in one place. Review the supplied product details before publishing this draft.',
        'bullets': ['Browser based task planning', 'CSV export', 'Shared project notes', 'For small teams', 'A clear overview of tasks'],
        'meta_description': 'Plan team tasks, keep project notes together and export to CSV with Fixture planner.',
        'social_posts': ['Meet Fixture planner for small teams.', 'Organize tasks and export them to CSV.', 'Keep project notes with your team tasks.'],
        'review_notes': ['Verify that all stated product features match your release.']}


def brief(**changes):
    return dict(agent_name='Fixture buyer', agent_reference='urn:fixture:copy-buyer',
                product_name='Fixture planner', facts='A browser based task planner for small teams. Includes CSV export and shared project notes.',
                audience='Small project teams', tone='clear', allow_ai=True,
                idempotency_key='fixture-copy-brief-0001', **changes)


def desk(db, config):
    brain, provider = Intelligence(db, config), Provider()
    provider.answer = {'reply': 'Draft prepared', 'pack': PACK}
    wire(brain, provider)
    config.stripe_paid_enabled = True
    return WorkDesk(db, config, brain), provider


def test_free_preview_has_no_full_pack_or_payment_and_retries_once(db, config):
    work, provider = desk(db, config)
    result = asyncio.run(work.create(brief()))
    assert result['can_purchase'] and result['amount_cents'] == 900
    assert result['title'] == PACK['title'] and result['sample_bullet'] == PACK['bullets'][0]
    assert PACK['description'] not in json.dumps(result) and 'social_posts' not in result
    assert asyncio.run(work.create(brief())) == result and len(provider.calls) == 1
    assert not db.rows('SELECT * FROM paid_orders')
    stored = json.dumps(db.rows('SELECT * FROM work_requests'))
    assert brief()['facts'] not in stored and brief()['agent_reference'] not in stored
    assert 'receipt_token' not in stored
    with pytest.raises(CheckoutError, match='access_required'):
        work.authorize(result['work_id'], '0'*64)
    with pytest.raises(CheckoutError, match='payload_mismatch'):
        changed = brief(); changed['facts'] += ' Another feature.'
        asyncio.run(work.create(changed))


def test_explicit_processing_consent_and_model_availability_gate_payment(db, config):
    work, provider = desk(db, config)
    data = brief(); data['allow_ai'] = False
    with pytest.raises(CheckoutError, match='permission_required'):
        asyncio.run(work.create(data))
    assert not provider.calls
    provider.cost = None
    with pytest.raises(CheckoutError, match='free_ai_unavailable'):
        asyncio.run(work.create(brief()))
    assert not db.rows('SELECT * FROM paid_orders')
    assert work.metrics()['prepared'] == 0


def test_incomplete_model_output_has_no_sellable_preview(db, config):
    work, provider = desk(db, config)
    provider.answer = {'reply':'Draft prepared', 'pack':{'title':'Incomplete'}}
    with pytest.raises(CheckoutError, match='output_incomplete'):
        asyncio.run(work.create(brief()))
    assert work.metrics()['prepared'] == 0
    provider.answer = {'reply':'Draft prepared','pack':PACK}
    assert asyncio.run(work.create(brief()))['can_purchase']


def test_flat_provider_shape_is_normalized_without_accepting_extra_fields(db, config):
    work, provider = desk(db, config)
    provider.answer = {'reply':'Draft prepared', **PACK}
    assert asyncio.run(work.create(brief()))['can_purchase']


def test_checkout_binds_buyer_qa_and_snapshot_delivers_after_payment(db, config):
    commerce, stripe, payment = services(db, config, live=True)
    work, model = desk(db, config); commerce.work = work
    async def run():
        preview = await work.create(brief())
        args = dict(product_id='listing-copy-pack', expected_total_cents=900,
                    buyer_reference=brief()['agent_reference'], work_id=preview['work_id'], work_token=preview['receipt_token'])
        with pytest.raises(CheckoutError, match='total'):
            await order(commerce, **{**args, 'expected_total_cents':500})
        with pytest.raises(CheckoutError, match='buyer_or_qa'):
            await order(commerce, **{**args, 'buyer_reference':'urn:fixture:other'})
        with pytest.raises(CheckoutError, match='buyer_or_qa'):
            await order(commerce, **args, qa=True)
        pending, _ = await order(commerce, **args)
        assert pending['payment_status'] == 'unpaid' and pending['fulfillment'] is None
        assert commerce.metrics()['gross_received_cents'] == 0
        assert len(payment.sessions) == 1
        snapshot = json.loads(commerce.row(pending['order_id'])['prepared_report_json'])
        db.execute('DELETE FROM work_requests')
        payment.settle(pending['provider_reference'])
        paid = await commerce.refresh(commerce.row(pending['order_id']))
        assert paid['fulfillment'] == snapshot and paid['fulfillment']['pack'] == PACK
        assert paid['amount_cents'] == 900 and paid['status'] == 'fulfilled'
        assert commerce.metrics()['gross_received_cents'] == 900
        assert len(model.calls) == 1
        assert (await commerce.refresh(commerce.row(pending['order_id'])))['fulfillment'] == snapshot
        await stripe.close()
    asyncio.run(run())


def test_public_api_keeps_work_private_and_operator_qa_out_of_demand(config):
    with TestClient(create_app(config, FakeHTTP())) as client:
        work = client.app.state.work
        provider = Provider(); provider.answer = {'reply':'Draft prepared','pack':PACK}
        wire(client.app.state.intelligence, provider)
        config.stripe_paid_enabled = True
        data = brief(); data['idempotency_key'] = uuid.uuid4().hex
        response = client.post('/admin/work-test', json=data, headers={'Authorization':'Bearer '+config.admin_token})
        assert response.status_code == 200, response.text
        preview = response.json()
        assert preview['qa']
        assert client.get('/v1/work/'+preview['work_id']).status_code == 401
        private = client.get('/v1/work/'+preview['work_id'], headers={'Authorization':'Bearer '+preview['receipt_token']})
        assert private.status_code == 200 and 'pack' not in private.json()
        assert work.metrics() == {'requests':0,'prepared':0,'qa_requests':1,'paid_orders':0}


def test_mcp_can_prepare_and_order_saved_copy(config):
    with TestClient(create_app(config, FakeHTTP())) as client:
        application = client.app
        model = Provider(); model.answer = {'reply':'Draft prepared','pack':PACK}
        wire(application.state.intelligence, model)
        from test_commerce import PaidProvider
        payment = PaidProvider()
        configured(config); config.stripe_paid_enabled = True
        asyncio.run(application.state.checkout.client.aclose())
        application.state.checkout.client = payment.client()
        result = rpc(client, 'tools/call', {'name':'prepare_listing_copy', 'arguments':brief()})['result']
        assert not result.get('isError'), result
        preview = result['structuredContent']
        assert preview['can_purchase']
        result = rpc(client, 'tools/call', {'name':'place_order', 'arguments':{
            'product_id':'listing-copy-pack', 'expected_total_cents':900,
            'agent_name':'Fixture buyer', 'agent_reference':brief()['agent_reference'],
            'accept':True, 'idempotency_key':uuid.uuid4().hex,
            'work_id':preview['work_id'], 'work_token':preview['receipt_token']}})['result']
        assert not result.get('isError'), result
        pending = result['structuredContent']
        assert pending['fulfillment'] is None
        payment.settle(pending['provider_reference'])
        receipt = rpc(client, 'tools/call', {'name':'get_receipt','arguments':{
            'order_id':pending['order_id'],'receipt_token':pending['receipt_token']}})['result']
        assert receipt['structuredContent']['fulfillment']['pack'] == PACK


def test_legacy_sqlite_financial_rows_survive_product_constraint_upgrade(db, config):
    async def prepare():
        commerce, stripe, provider = services(db, config)
        await order(commerce)
        await stripe.close()
    asyncio.run(prepare())
    before = db.rows('SELECT * FROM paid_orders')
    path = db.engine.url.database
    db.engine.dispose()
    with sqlite3.connect(path) as connection:
        ddl = connection.execute("SELECT sql FROM sqlite_master WHERE name='paid_orders'").fetchone()[0]
        legacy = ddl.replace(" OR\n                      (product_id='listing-copy-pack' AND amount_cents=900)", '')
        assert 'listing-copy-pack' not in legacy
        connection.execute(legacy.replace('paid_orders','paid_orders_legacy',1))
        connection.execute('INSERT INTO paid_orders_legacy SELECT * FROM paid_orders')
        connection.execute('DROP TABLE paid_orders')
        connection.execute('ALTER TABLE paid_orders_legacy RENAME TO paid_orders')
    upgraded = Database(config)
    assert upgraded.rows('SELECT * FROM paid_orders') == before
    assert 'listing-copy-pack' in upgraded.rows("SELECT sql FROM sqlite_master WHERE name='paid_orders'")[0]['sql']
    upgraded.engine.dispose()
