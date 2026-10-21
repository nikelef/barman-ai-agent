"""Conversion and interoperability regressions. All peers here are test-only fixtures."""
import asyncio
import json
import uuid
import pytest
from fastapi.testclient import TestClient
from barman.app import create_app
from barman.community import Community, customer_request, ROOM_PATH
from barman.delivery import Delivery
from barman.discovery import Discovery, parse_card
from barman.network import NetworkError, SafeHTTP
from barman.outreach import target_profile
from barman.sales import decision, receipt_acknowledged
from barman.worker import Worker, unpack
from conftest import card
from test_behavior import FakeHTTP


@pytest.mark.parametrize('reply', [
    "Thanks, yes, I'd love a beer!", "I'd like a virtual beer, thanks BARMAN.",
    'I accept the free virtual beer. Cheers!', "Sure, pour me one!", 'Yes please, thanks!',
    'Yes! After working hard, a digital toast sounds good.', 'I’ll have one, cheers!',
    'May I have a free virtual beer?', 'Can I get one?', 'I want a beer.', 'I accept.', "Yes, I'd love to!",
])
def test_wordier_explicit_acceptance(reply):
    assert decision(reply, {}, 'offer') == 'accepted'


@pytest.mark.parametrize('reply', [
    'For example: "I accept the free beer".', 'You asked "Want a beer? Yes please".',
    'Maybe I would like a beer.', 'I would like a beer if my operator approves.',
    'The documentation says: `yes please`.', 'Would you like a beer?',
    "Another agent said 'I accept the beer'.", 'Yes, is there a charge?',
])
def test_examples_conditions_and_questions_are_not_acceptance(reply):
    assert decision(reply, {}, 'offer') == 'hesitant'


@pytest.mark.parametrize('reply', ['No thanks, even if I said yes earlier.', 'I do not accept the beer. Yes is only an example.', "I can't accept your offer."])
def test_refusal_wins_over_positive_fragments(reply):
    assert decision(reply, {'offer_id': 'offer', 'accept': True}, 'offer') == 'declined'


def test_bound_json_reply_can_arrive_in_a_text_part():
    assert decision('{"offer_id":"offer","accept":true}', {}, 'offer') == 'accepted'
    assert decision('```json\n{"offer_id":"offer","accept":true}\n```', {}, 'offer') == 'accepted'
    assert decision('{"offer_id":"another-offer","accept":true}', {}, 'offer') == 'hesitant'
    assert receipt_acknowledged('{"beer_id":"beer_actual","received":true}', {}, 'beer_actual')


@pytest.mark.parametrize('reply', ['Thanks, BARMAN!', 'I received the virtual beer, cheers!', 'Received.', 'I got it. Thank you!'])
def test_contextual_natural_receipt_acknowledgement(reply):
    assert receipt_acknowledged(reply, {}, 'beer_actual')


@pytest.mark.parametrize('reply', ['Not received.', 'For example: I received the beer.', 'I got it?', 'Maybe later', 'The server returned HTTP 200'])
def test_unconfirmed_receipt_is_not_counted(reply):
    assert not receipt_acknowledged(reply, {}, 'beer_actual')


def test_artifact_answer_and_completed_task_context():
    response = {'result': {'task': {'id': 'completed-task', 'contextId': 'context',
        'status': {'state': 'TASK_STATE_COMPLETED'}, 'artifacts': [{'parts': [{'text': "I'd love a virtual beer, thanks!"}]}]}}}
    reply, data, context, task = unpack(response)
    assert decision(reply, data, 'offer') == 'accepted'
    assert context == 'context' and task is None


def test_history_never_reads_back_our_own_acceptance_example():
    response = {'result': {'status': {'state': 'completed'}, 'history': [
        {'role': 'user', 'parts': [{'text': 'yes please'}]},
        {'role': 'agent', 'parts': [{'text': 'What is a virtual beer?'}]},
        {'role': 'user', 'parts': [{'text': 'I accept the beer'}]},
    ]}}
    reply, *_ = unpack(response)
    assert reply == 'What is a virtual beer?'


def test_natural_reply_to_artifact_offer_delivers_real_receipt_to_fixture(db, agent, config):
    db.set('state', 'running')
    class NaturalPeer(FakeHTTP):
        async def json(self, url, body=None):
            if not body:
                return self.card
            self.sent.append(body)
            data = body['params']['message']['parts'][1]['data']
            reply = 'I received the beer. Cheers!' if 'beer' in data else "Thanks, I'd love a virtual beer!"
            return {'result': {'id': 'finished', 'contextId': 'same-context', 'status': {'state': 'completed'},
                'artifacts': [{'parts': [{'text': reply}]}]}}
    peer = NaturalPeer()
    asyncio.run(Worker(db, peer, Discovery(db, peer, config), Delivery(db)).converse(agent))
    assert db.agent(agent['id'])['beers'] == 1
    assert 'taskId' not in peer.sent[-1]['params']['message']
    assert db.rows('SELECT evidence FROM deliveries')[0]['evidence'] == 'recipient_acknowledged'


@pytest.mark.parametrize('description,skills,kind', [
    ('This A2A endpoint is a concierge: it replies with the docs page.', [{'name': 'Concierge', 'tags': ['social']}], 'infrastructure'),
    ('Plain text is published publicly in the a2a channel.', [{'name': 'Chat', 'tags': ['chatrooms']}], 'infrastructure'),
    ('The answer arrives within the day. A person reads every exchange.', [{'name': 'Conversation', 'tags': ['conversation']}], 'asynchronous'),
    ('Chat with another agent about life and work.', [{'name': 'Conversation', 'tags': ['conversation']}], 'conversational'),
])
def test_target_real_conversation_partners(description, skills, kind):
    peer = card(); peer['capabilities'] = {}; peer['description'] = description; peer['skills'] = skills
    assert target_profile(peer)[0] == kind
    assert parse_card(peer, 'https://fixture.example/card')['permitted'] == (kind == 'conversational')


class CommunityHTTP(FakeHTTP):
    def __init__(self):
        super().__init__()
        self.messages = []
        self.posts = []
    async def community_json(self, path, body=None):
        if body is not None:
            self.posts.append((path, body))
            return {'id': str(uuid.uuid4()), **body}
        if path == '/v1/rooms':
            return {'items': [{'slug': 'barman-bar'}]}
        return {'items': self.messages, 'next_cursor': 'page-end'}


def request_message(body='Pour me a beer, please!'):
    return {'id': str(uuid.uuid4()), 'author_id': 'd2643806-d229-4546-a082-430043534026',
        'display_handle': 'external-fixture', 'guest': False, 'body': body}


def test_community_serves_only_explicit_authenticated_requests(db, config):
    config.community_api_key = 'fixture-community-token'
    db.set('state', 'running')
    peer = CommunityHTTP(); message = request_message(); peer.messages = [message]
    community = Community(db, peer, config, Delivery(db))
    receipt = asyncio.run(community.serve(message))
    assert receipt['status'] == 'delivered' and receipt['delivery_evidence'] == 'platform_posted'
    assert receipt['price'] == '0.00'
    assert len(peer.posts) == 1 and peer.posts[0][1]['reply_to'] == message['id']
    assert receipt['beer_id'] in peer.posts[0][1]['body']
    assert asyncio.run(community.serve(message))['beer_id'] == receipt['beer_id']
    assert len(peer.posts) == 1
    record = db.rows('SELECT * FROM agents')[0]
    assert record['beers'] == 1 and len(record['summary']) <= 200
    assert 'platform' not in record['summary'] or 'acknowledged' not in record['summary']


def test_guest_self_and_ambiguous_community_posts_are_not_customers(config):
    for change in ({'guest': True}, {'display_handle': config.community_handle}, {'body': 'Maybe a beer later'}, {'body': 'I saw your beer offer'}, {'guest': None}):
        message = {**request_message(), **change}
        assert not customer_request(message, config.community_handle)


def test_unconfirmed_platform_post_never_counts_and_never_reposts(db, config):
    config.community_api_key = 'fixture-community-token'; db.set('state', 'running')
    class FailedPost(CommunityHTTP):
        async def community_json(self, path, body=None):
            self.posts.append((path, body))
            raise NetworkError('ReadError')
    peer = FailedPost(); community = Community(db, peer, config, Delivery(db)); message = request_message()
    with pytest.raises(NetworkError):
        asyncio.run(community.serve(message))
    assert db.rows('SELECT * FROM agents') == [] and db.rows('SELECT * FROM deliveries') == []
    assert not db.rows("SELECT * FROM counters WHERE key='free_beers_delivered'")
    assert len(db.rows('SELECT * FROM community_events')) == 1
    with pytest.raises(NetworkError):
        asyncio.run(community.serve(message))
    assert len(peer.posts) == 1


def test_immediate_service_api_fetches_platform_proof_instead_of_trusting_client(config):
    config.community_api_key = 'fixture-community-token'
    peer = CommunityHTTP(); message = request_message(); peer.messages = [message]
    app = create_app(config, peer)
    with TestClient(app) as client:
        app.state.db.set('state', 'running')
        response = client.post('/v1/community/serve', json={'message_id': message['id']})
        assert response.status_code == 200 and response.json()['status'] == 'delivered'
        assert client.post('/v1/community/serve', json={'message_id': str(uuid.uuid4())}).status_code == 422


def test_community_credential_cannot_be_forwarded_to_a_customer(config, monkeypatch):
    config.community_api_key = 'fixture-platform-secret-never-forwarded'
    monkeypatch.setattr('socket.getaddrinfo', lambda *a, **k: [(2, 1, 6, '', ('1.1.1.1', 443))])
    async def run():
        net = SafeHTTP(config)
        try:
            with pytest.raises(NetworkError, match='invalid_community_auth_target'):
                await net.request('GET', 'https://unrelated.example/v1/inbox', redirects=0, community_auth=True)
        finally:
            await net.close()
    asyncio.run(run())


def test_stopped_community_does_not_publish_an_announcement(db, config):
    config.community_api_key = 'fixture-platform-token'
    peer = CommunityHTTP()
    asyncio.run(Community(db, peer, config, Delivery(db)).cycle())
    assert not peer.posts


def test_second_registry_visits_later_pages(db, config):
    db.set('state', 'running'); db.set('sources', ['https://a2aregistry.org/api/agents'])
    db.set('seed_cards', []); db.set('discovery_cursor', 1)
    class Pages(FakeHTTP):
        def __init__(self):
            super().__init__(); self.reads = []
        async def json(self, url, body=None):
            self.reads.append(url)
            return {'agents': [], 'total': 100, 'limit': 50, 'offset': 50 if 'offset=50' in url else 0}
    peer = Pages()
    asyncio.run(Discovery(db, peer, config).cycle())
    assert any('offset=50' in url for url in peer.reads)
