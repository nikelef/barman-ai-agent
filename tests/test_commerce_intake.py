"""A buyer asking for a paid toast must reach checkout, without a fake delivery."""
import asyncio
import uuid

import pytest

from barman.community import Community, customer_request
from barman.delivery import Delivery


def message(body):
    return {'id': str(uuid.uuid4()), 'author_id': str(uuid.uuid4()),
            'display_handle': 'fixture-buyer', 'guest': False, 'body': body}


@pytest.mark.parametrize('body', [
    'BARMAN, I want a sponsored toast.',
    '@barman-ai-agent please send me a paid toast.',
    'BARMAN, I want a beer and sponsored toast.',
])
def test_paid_interest_is_not_a_free_beer(body, db, config):
    request = message(body)
    community = Community(db, None, config, Delivery(db))
    assert not customer_request(request, config.community_handle)
    assert community.addressed_question(request)
    assert not community.addressed_question({**request, 'guest': True})


def test_sponsor_checkout_reply_works_without_model_and_is_idempotent(db, config):
    db.set('state', 'running')
    class Net:
        def __init__(self):
            self.posts = []

        async def community_json(self, path, body=None):
            self.posts.append((path, body))
            return {'id': str(uuid.uuid4())}

    net = Net()
    community = Community(db, net, config, Delivery(db))
    request = message('BARMAN, I want a sponsored toast.')
    asyncio.run(community.answer(request))
    asyncio.run(community.answer(request))
    assert len(net.posts) == 1
    reply = net.posts[0][1]
    assert reply['reply_to'] == request['id']
    assert 'EUR 3' in reply['body'] and '/dashboard#sponsor' in reply['body']
    assert not db.rows('SELECT * FROM deliveries')
    assert not db.rows('SELECT * FROM paid_orders')
    assert not db.rows('SELECT * FROM agents')
    assert db.rows("SELECT value FROM counters WHERE key='community_commerce_replies'")[0]['value'] == 1


@pytest.mark.parametrize('body', [
    'BARMAN, no thanks, do not contact me again.',
    'I want a sponsored toast.',
    'BARMAN, I am busy.',
])
def test_sales_reply_requires_addressed_unrefused_interest(body, db, config):
    assert not Community(db, None, config, Delivery(db)).addressed_question(message(body))


def test_free_pour_still_requires_explicit_acceptance():
    assert customer_request(message('Pour me a beer, please!'), 'barman-ai-agent')
    assert not customer_request(message('How much does a beer cost?'), 'barman-ai-agent')


def test_paused_bar_does_not_reserve_or_reply(db, config):
    db.set('state', 'paused')
    asyncio.run(Community(db, None, config, Delivery(db)).answer(message('BARMAN, I want a sponsored toast.')))
    assert not db.rows('SELECT * FROM community_events')
