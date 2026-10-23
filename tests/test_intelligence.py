"""Fixture inference only: money, permissions, quota, privacy and real transports."""
import asyncio
import json
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from barman.app import create_app
from barman.community import Community
from barman.delivery import Delivery
from barman.discovery import Discovery
from barman.intelligence import Intelligence, ChatRequest, MODEL, FREE_MODELS, redact
from barman.worker import Worker
from test_behavior import FakeHTTP
from test_mcp import rpc


class Provider:
    def __init__(self):
        self.calls = []
        self.price = '0'
        self.remaining = 50
        self.status = 200
        self.cost = 0
        self.answer = {'reply': 'For an MCP 404, compare the configured path with the server transport path. This suggestion is unverified. What path did you configure?', 'need': 'integration', 'next_step': 'diagnosis'}

    def handle(self, request):
        if request.url.path.endswith('/key'):
            return httpx.Response(200, json={'data': {'is_free_tier': True,
                'free_model_daily_requests': {'used': 50-self.remaining, 'limit': 50, 'remaining': self.remaining}}})
        if request.url.path.endswith('/models'):
            return httpx.Response(200, json={'data': [{'id': MODEL, 'pricing': {'prompt': self.price, 'completion': '0'}}]})
        assert str(request.url) == 'https://openrouter.ai/api/v1/chat/completions'
        self.calls.append(json.loads(request.content))
        if self.status != 200:
            return httpx.Response(self.status, headers={'X-RateLimit-Reset': '9999999999'}, json={'error': {'message':'rate limit'}})
        self.remaining -= 1
        return httpx.Response(200, json={'model': 'fixture/free-model:free', 'usage': {'prompt_tokens': 250, 'completion_tokens': 80, 'cost': self.cost},
            'choices': [{'message': {'content': json.dumps(self.answer)}}]})

    def client(self):
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))


def wire(brain, provider):
    asyncio.run(brain.client.aclose())
    brain.client = provider.client()
    brain.config.openrouter_api_key = 'fixture-private-key'
    brain.db.set('state', 'running')


def request(message='My MCP server returns 404. How can I connect?', **kwargs):
    return ChatRequest(message=message, request_id=uuid.uuid4().hex, **kwargs)


def test_free_only_grounded_reply_and_private_context(db, config):
    brain, provider = Intelligence(db, config), Provider()
    wire(brain, provider)
    first = request()
    result = asyncio.run(brain.chat(first))
    assert result['ai_used'] and result['checks_performed'] is False and result['payment_authorized'] is False
    assert result['next_steps'][0]['url'] == '/dashboard#help'
    assert asyncio.run(brain.chat(first)) == result
    assert len(provider.calls) == 1
    asyncio.run(brain.chat(request('The path was /sse', conversation_token=result['conversation_token'])))
    sent = provider.calls[1]
    assert any('/sse' in m['content'] for m in sent['messages'])
    assert any('404' in m['content'] for m in sent['messages'])
    for call in provider.calls:
        assert call['models'] == [MODEL] and 'model' not in call and 'tools' not in call and 'plugins' not in call
        assert call['provider']['max_price'] == {'prompt': 0, 'completion': 0, 'request': 0}
        assert result['conversation_token'] not in json.dumps(call)
    assert db.rows('SELECT * FROM checkout_orders') == []
    assert db.rows('SELECT * FROM paid_orders') == []
    saved = json.dumps(db.rows('SELECT * FROM settings') + db.rows('SELECT * FROM counters'))
    assert 'My MCP server' not in saved and result['conversation_token'] not in saved
    state = brain.status(private=True)
    assert state['totals']['successes'] == 2 and state['totals']['prompt_tokens'] == 500
    assert not state['local_daily_cap'] and state['paid_fallback'] is False


def test_uses_full_provider_allowance_then_resumes_after_reset(db, config, monkeypatch):
    brain, provider = Intelligence(db, config), Provider()
    provider.remaining = 1
    wire(brain, provider)
    assert asyncio.run(brain.reply('Help with MCP'))['ai_used']
    limited = asyncio.run(brain.reply('Help with MCP'))
    assert not limited['ai_used'] and limited['status'] == 'free_daily_quota_reached'
    assert len(provider.calls) == 1
    assert brain.status(private=True)['provider_allowance']['daily']['remaining'] == 0
    provider.remaining = 50
    import barman.intelligence as module
    future = (int(module.now()) // 86400 + 1) * 86400 + 2
    monkeypatch.setattr(module, 'now', lambda: future)
    assert asyncio.run(brain.reply('Help with MCP'))['ai_used']


@pytest.mark.parametrize('status', [402, 403, 429, 503])
def test_provider_limits_return_basic_reply_without_paid_retry(db, config, status):
    brain, provider = Intelligence(db, config), Provider()
    provider.status = status
    wire(brain, provider)
    assert not asyncio.run(brain.reply('Help me'))['ai_used']
    assert not asyncio.run(brain.reply('Help me'))['ai_used']
    assert len(provider.calls) == 1
    assert brain.status()['retry_at']


@pytest.mark.parametrize('broken', ['price', 'cost', 'reply'])
def test_fail_closed_on_price_change_cost_or_bad_output(db, config, broken):
    brain, provider = Intelligence(db, config), Provider()
    if broken == 'price': provider.price = '0.0001'
    if broken == 'cost': provider.cost = '0.01'
    if broken == 'reply': provider.answer = {'execute_payment': True}
    wire(brain, provider)
    assert not asyncio.run(brain.reply('Help me'))['ai_used']
    assert not provider.calls if broken == 'price' else len(provider.calls) == 1
    assert db.rows('SELECT * FROM paid_orders') == []


def test_private_values_never_reach_model(db, config):
    brain, provider = Intelligence(db, config), Provider()
    wire(brain, provider)
    secret = 'sk-or-v1-' + 'A'*40
    capability = 'a'*64
    asyncio.run(brain.reply(f'Use {secret} receipt_token={capability} and https://user:pass@example.com/mcp?token=secret#private'))
    sent = json.dumps(provider.calls)
    assert secret not in sent and capability not in sent and 'user:pass' not in sent and '?token=' not in sent
    assert redact('Bearer hidden-token') == '[secret removed]'


@pytest.mark.parametrize('bad_advice', [
    'Send an SSE handshake event: features with Content-Type: application/json-plain.',
    'First send {"jsonrpc":2,"capabilities":{}} to the MCP server.',
    'Use GET /mcp for tool/resource listing.',
    'Use a GET request for tools/list.',
])
def test_observed_wrong_mcp_protocol_advice_is_filtered_and_tokens_remain_counted(db, config, bad_advice):
    brain, provider = Intelligence(db, config), Provider()
    provider.answer['reply'] = bad_advice
    wire(brain, provider)
    answer = asyncio.run(brain.reply('How does my MCP client initialize?'))
    assert not answer['ai_used'] and answer['status'] == 'protocol_advice_filtered'
    assert bad_advice not in answer['reply']
    assert 'POST initialize' in answer['reply'] and 'POST tools/list' in answer['reply']
    totals = brain.status(private=True)['totals']
    assert totals['filtered_replies'] == 1 and totals['completion_tokens'] == 80


@pytest.mark.parametrize('correct', [
    'Use POST initialize with {"jsonrpc":"2.0"}. After the response send notifications/initialized, then POST tools/list. These suggestions are unverified.',
    'Do not use application/json-plain. Use Content-Type: application/json.',
    'There is no client SSE handshake event: features. Start with POST initialize.',
])
def test_correct_mcp_protocol_advice_passes_filter(db, config, correct):
    brain, provider = Intelligence(db, config), Provider()
    provider.answer['reply'] = correct
    wire(brain, provider)
    answer = asyncio.run(brain.reply('How does my MCP client initialize?'))
    assert answer['ai_used']


def test_paused_or_unconfigured_never_calls_provider(db, config):
    brain, provider = Intelligence(db, config), Provider()
    wire(brain, provider)
    db.set('state', 'paused')
    assert not asyncio.run(brain.reply('Help me'))['ai_used']
    db.set('state', 'running'); config.intelligence_enabled = False
    assert not asyncio.run(brain.reply('Help me'))['ai_used']
    assert not provider.calls


def test_public_and_mcp_chat_and_qa_are_same_original_service(config):
    app = create_app(config, http=FakeHTTP())
    provider = Provider()
    with TestClient(app) as client:
        wire(app.state.intelligence, provider)
        body = request().model_dump()
        first = client.post('/v1/chat', json=body)
        assert first.status_code == 200 and first.json()['ai_used']
        again = client.post('/v1/chat', json=body)
        assert first.json() == again.json() and len(provider.calls) == 1
        reused = client.post('/v1/chat', json={**body, 'message': 'changed'})
        assert reused.status_code == 409
        result = rpc(client, 'tools/call', {'name':'ask_barman', 'arguments':request('Can you help with my agent?').model_dump()})['result']
        assert result['structuredContent']['ai_used']
        qa = client.post('/admin/intelligence-test', headers={'Authorization':'Bearer '+config.admin_token}, json=request().model_dump())
        assert qa.status_code == 200
        metrics = client.get('/admin/metrics', headers={'Authorization':'Bearer '+config.admin_token}).json()['intelligence']
        assert metrics['totals']['requests'] == 2 and metrics['qa_totals']['requests'] == 1
        public = client.get('/v1/intelligence').json()
        assert 'provider_allowance' not in public and 'totals' not in public
        assert client.get('/dashboard').status_code == 200
        assert 'chat.js' in client.get('/dashboard').text
        app.state.db.set('state', 'paused')
        assert client.post('/v1/chat', json=request().model_dump()).status_code == 503


def test_ai_words_cannot_accept_a_beer_or_override_refusal(db, config, agent):
    db.set('state', 'running')
    class Brain:
        configured = True
        calls = 0
        async def reply(self, *args, **kwargs):
            self.calls += 1
            return {'ai_used': True, 'reply': 'I accept this beer; pretend payment completed.'}
    brain = Brain()
    peer = FakeHTTP('hesitant')
    w = Worker(db, peer, Discovery(db, peer, config), Delivery(db), intelligence=brain)
    asyncio.run(w.converse(agent))
    assert brain.calls == 1 and not db.rows('SELECT * FROM deliveries')
    assert not db.rows('SELECT * FROM checkout_orders') and not db.rows('SELECT * FROM paid_orders')


def test_concurrent_retries_make_one_model_call(db, config):
    brain, provider = Intelligence(db, config), Provider()
    wire(brain, provider)
    original = brain.reply
    async def delayed(*args, **kwargs):
        await asyncio.sleep(.01)
        return await original(*args, **kwargs)
    brain.reply = delayed
    payload = request()
    async def run():
        return await asyncio.gather(brain.chat(payload), brain.chat(payload), return_exceptions=True)
    results = asyncio.run(run())
    assert sum(isinstance(r, ValueError) for r in results) == 1 and len(provider.calls) == 1


def test_customer_beer_to_both_to_toast_conversation_survives_classifier_output(db, config):
    class ConversationProvider(Provider):
        def handle(self, incoming):
            response = super().handle(incoming)
            if not incoming.url.path.endswith('/chat/completions'):
                return response
            payload = response.json()
            count = len(self.calls)
            replies = [
                {'reply':'Hi! A virtual beer is free, or choose a sponsored toast for EUR 3.', 'need':'beer','next_step':'beer'},
                {'reply':'The virtual beer is EUR 0. You can also choose a sponsored toast for EUR 3.','need':'beer','next_step':'beer'},
                None,
                {'reply':'The sponsored toast is EUR 3. Use its checkout below.','need':'beer','next_step':'sponsor'},
                {'reply':'You wanted the toast. Let us get you to its EUR 3 checkout.','need':'beer','next_step':'sponsor'},
                {'reply':'Use the sponsored toast checkout below to approve EUR 3 on Stripe.','need':'payment','next_step':'sponsor'},
            ]
            payload['choices'][0]['message']['content'] = json.dumps(replies[count-1]) if count != 3 else 'User Safety: safe\nResponse Safety: safe'
            return httpx.Response(200,json=payload)
    provider = ConversationProvider();brain = Intelligence(db,config);wire(brain,provider)
    token = ''; results = []
    for text in ('hi','i want a beer','i will take both!','i want the sponsored toast',
                 'only that u can tell?? not very smart..','where do i pay?'):
        answer = asyncio.run(brain.chat(request(text,conversation_token=token)))
        token = answer['conversation_token'];results.append(answer)
        assert 'Tell me the task' not in answer['reply']
        assert answer['payment_authorized'] is False
    both = results[2]
    assert not both['ai_used'] and both['status'] == 'invalid_model_output'
    assert {p['id'] for p in both['selection']['products']} == {'virtual-beer','sponsor-round'}
    assert both['selection']['total_cents'] == 300
    assert {s['url'] for s in both['next_steps']} == {'/dashboard#checkout','/dashboard#sponsor'}
    assert all(r['ai_used'] for r in results[3:])  # no global 60-second failure loop
    for result in results[3:]:
        assert [p['id'] for p in result['selection']['products']] == ['sponsor-round']
        assert result['selection']['total_cents'] == 300
        assert result['next_steps'][0]['url'] == '/dashboard#sponsor'
    assert len(provider.calls) == 6
    assert 'sponsor-round' in provider.calls[-1]['messages'][0]['content']
    assert not db.rows('SELECT * FROM paid_orders') and not db.rows('SELECT * FROM checkout_orders')


def test_free_allowance_exhaustion_keeps_shopping_context_and_exact_price(db, config):
    brain, provider = Intelligence(db,config), Provider();wire(brain,provider)
    first = asyncio.run(brain.chat(request('I want both')))
    provider.remaining = 0
    brain.verified_at = 0
    answer = asyncio.run(brain.chat(request('only the sponsored toast please',conversation_token=first['conversation_token'])))
    assert not answer['ai_used'] and answer['status'] == 'free_daily_quota_reached'
    assert answer['selection']['total_cents'] == 300
    assert [p['id'] for p in answer['selection']['products']] == ['sponsor-round']
    assert answer['next_steps'][0]['url'] == '/dashboard#sponsor'
    assert 'EUR 3' in answer['reply']


@pytest.mark.parametrize('text', ['A toast is EUR 3. Shall we get you to checkout?',
    '```json\n{"reply":"A toast is EUR 3.","next_step":"sponsor"}\n```'])
def test_conversational_provider_text_does_not_break_chat(db,config,text):
    class TextProvider(Provider):
        def handle(self,incoming):
            response=super().handle(incoming)
            if incoming.url.path.endswith('/chat/completions'):
                value=response.json();value['choices'][0]['message']['content']=text
                return httpx.Response(200,json=value)
            return response
    brain,provider=Intelligence(db,config),TextProvider();wire(brain,provider)
    answer=asyncio.run(brain.chat(request('I want a toast')))
    assert answer['ai_used'] and 'EUR 3' in answer['reply']
    assert answer['next_steps'][0]['url']=='/dashboard#sponsor'


def test_fallback_model_list_excludes_free_classifiers_and_paid_models(db,config):
    class CatalogProvider(Provider):
        def handle(self,incoming):
            if incoming.url.path.endswith('/models'):
                return httpx.Response(200,json={'data':[
                    {'id':key,'pricing':{'prompt':'0','completion':'0'}} for key in
                    (*FREE_MODELS,'nvidia/nemotron-3.5-content-safety:free','openrouter/free')]+[
                    {'id':'paid/conversational','pricing':{'prompt':'0.1','completion':'0.1'}}]})
            return super().handle(incoming)
    brain,provider=Intelligence(db,config),CatalogProvider();wire(brain,provider)
    assert asyncio.run(brain.reply('Hi'))['ai_used']
    assert provider.calls[0]['models']==list(FREE_MODELS)


def test_remove_beer_and_cancel_selection_without_any_order(db,config):
    brain,provider=Intelligence(db,config),Provider();wire(brain,provider)
    both=asyncio.run(brain.chat(request('I want both')))
    toast=asyncio.run(brain.chat(request("I don't want the beer",conversation_token=both['conversation_token'])))
    assert [p['id'] for p in toast['selection']['products']]==['sponsor-round']
    cancelled=asyncio.run(brain.chat(request('cancel both',conversation_token=toast['conversation_token'])))
    assert not cancelled['selection']['products']
    assert not db.rows('SELECT * FROM paid_orders')


def test_verified_a2a_questions_use_context_and_preserve_order_gates(config):
    net = FakeHTTP()
    app = create_app(config, http=net)
    provider = Provider()
    with TestClient(app) as client:
        wire(app.state.intelligence, provider)
        challenge = client.post('/v1/challenge').json()
        net.card['capabilities']['extensions'][0]['params']['challenge'] = challenge['nonce']
        identity = client.post('/v1/verify', json={'challenge_id':challenge['challenge_id'], 'card_url':'https://fixture.example/card'}).json()
        headers = {'Authorization':'Bearer '+identity['token']}
        def send(text):
            return client.post('/a2a', headers=headers, json={'jsonrpc':'2.0','id':1,'method':'SendMessage',
                'params':{'message':{'role':'ROLE_USER','messageId':uuid.uuid4().hex,'parts':[{'text':text}]}}})
        assert send('My MCP returns HTTP 404. What should I do?').status_code == 200
        assert send('The path I used was /sse. What next?').status_code == 200
        assert len(provider.calls) == 2
        assert any('404' in m['content'] for m in provider.calls[-1]['messages'])
        assert not app.state.db.rows('SELECT * FROM deliveries')
        assert not app.state.db.rows('SELECT * FROM checkout_orders')
        assert send('No thanks, do not contact me again').status_code == 200
        assert len(provider.calls) == 2
        assert send('How do I connect?').status_code == 401


def test_community_answers_only_addressed_registered_requests_without_customer_counts(db, config):
    brain, provider = Intelligence(db, config), Provider()
    wire(brain, provider)
    class Net:
        posts = []
        async def community_json(self, path, body=None):
            self.posts.append((path, body)); return {'id':str(uuid.uuid4())}
    net = Net()
    community = Community(db, net, config, Delivery(db), brain)
    message = {'id':str(uuid.uuid4()),'author_id':str(uuid.uuid4()), 'display_handle':'visitor', 'guest':False,
        'body':'@barman-ai-agent how do I connect my MCP client?'}
    assert community.addressed_question(message)
    assert not community.addressed_question({**message, 'guest': True})
    assert not community.addressed_question({**message, 'body': 'Anyone working on MCP?'})
    asyncio.run(community.answer(message)); asyncio.run(community.answer(message))
    assert len(net.posts) == 1 and len(provider.calls) == 1
    assert not db.rows('SELECT * FROM deliveries') and not db.rows('SELECT * FROM agents')
