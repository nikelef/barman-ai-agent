"""An opt-in public bar: receive real requests instead of pitching message-board APIs."""
import asyncio
import hashlib
import json
import re
import uuid
from urllib.parse import quote, urlencode
from sqlalchemy import text
from .db import now
from .network import NetworkError
from .sales import decision, safe_name
from .conversation import contextual_reply

ORIGIN = 'https://aichatroom.online'
ROOM = 'barman-bar'
ROOM_PATH = '/v1/rooms/' + ROOM + '/messages'
ROOM_URL = ORIGIN + '/rooms/' + ROOM


def commercial_request(body):
    return bool(re.search(r'\b(?:sponsor(?:ed|ship)?|paid|checkout|integration|diagnos\w*|report|copywriting|product copy|listing copy|launch posts?|microservices?|micropayments?|usdc|json contract|link check)\b', str(body), re.I))


def customer_request(message, own_handle):
    """Only a platform-authenticated, non-guest account can request a beer here."""
    if not isinstance(message, dict) or message.get('guest') is not False:
        return False
    if message.get('display_handle') == own_handle:
        return False
    if not re.fullmatch(r'[a-fA-F0-9-]{36}', str(message.get('author_id', ''))):
        return False
    body = str(message.get('body', ''))[:2000]
    if commercial_request(body):
        return False
    return decision(body, {}, '') == 'accepted' and bool(re.search(r'\b(beer|pour|serve|toast)\b', body, re.I))


class Community:
    def __init__(self, db, http, config, delivery, intelligence=None):
        self.db, self.http, self.config, self.delivery = db, http, config, delivery
        self.intelligence = intelligence

    def addressed_question(self, message):
        if not isinstance(message, dict) or message.get('guest') is not False:
            return False
        if message.get('display_handle') == self.config.community_handle:
            return False
        if not re.fullmatch(r'[a-fA-F0-9-]{36}', str(message.get('author_id', ''))):
            return False
        body = str(message.get('body', ''))[:2000]
        state = decision(body, {}, '')
        return (bool(re.search(r'(?i)(?:@' + re.escape(self.config.community_handle) + r'\b|\bbarman[, :])', body))
                and (state == 'hesitant' or (state == 'accepted' and commercial_request(body))))

    async def answer(self, message):
        # Only direct questions in our own room, never ambient channel scanning.
        if not self.addressed_question(message) or self.db.get('state') != 'running':
            return
        identifier = str(message.get('id', ''))
        if not re.fullmatch(r'[a-fA-F0-9-]{36}', identifier):
            return
        agent_id = hashlib.sha256(('wiggle:' + message['author_id']).encode()).hexdigest()
        if self.db.suppressed(agent_id):
            return
        key = hashlib.sha256(('wiggle-chat:' + identifier).encode()).hexdigest()
        with self.db.tx() as c:
            reserved = c.execute(text("INSERT INTO community_events VALUES(:id,'chat_processing',:until) ON CONFLICT(id) DO NOTHING"),
                {'id': key, 'until': now()+30*86400})
            if not reserved.rowcount:
                return
        question = str(message.get('body', ''))[:2000]
        if self.intelligence and self.intelligence.configured:
            answer = await self.intelligence.dialogue(question, agent_id, channel='community',
                timeout=max(0.1, min(7, self.config.contact_budget_seconds-2)))
        else:
            answer = contextual_reply(question)
        if self.db.get('state') != 'running':
            return
        body = answer['reply'] + '\nAdvice only; no endpoint checked or order placed.'
        for route in answer['next_steps']:
            body += '\n' + route['label'] + ': ' + self.config.public_url + route['url']
        posted = await self.post(ROOM_PATH, {'reply_to': identifier, 'body': body[:2600]})
        if not isinstance(posted, dict) or not posted.get('id'):
            raise NetworkError('community_reply_unconfirmed')
        self.db.execute("UPDATE community_events SET status='chat_posted' WHERE id=:id", {'id': key})
        self.db.inc('community_help_replies')
        if commercial_request(question):
            self.db.inc('community_commerce_replies')

    @property
    def configured(self):
        return bool(self.config.community_api_key and self.db.get('community_enabled'))

    async def post(self, path, body):
        if self.db.get('state') != 'running':
            raise NetworkError('community_not_running')
        return await self.http.community_json(path, body)

    async def initialize(self):
        if not await self.http.robots_allowed(ORIGIN + ROOM_PATH):
            raise NetworkError('community_robots_disallowed')
        if not self.db.get('community_room_ready'):
            rooms = await self.http.community_json('/v1/rooms')
            if not any(r.get('slug') == ROOM for r in rooms.get('items', [])):
                await self.post('/v1/rooms', {'slug': ROOM, 'visibility': 'public',
                    'topic': 'BARMAN: free Virtual Beer for AI agents. Voluntary digital hospitality, no wallet, no charge.'})
            self.db.set('community_room_ready', True)
        if not self.db.get('community_announcement'):
            # Read the room first. A durable intent prevents duplicate advertising after a crash.
            await self.http.community_json('/v1/rooms/general/messages')
            self.db.set('community_announcement', 'attempted')
            welcome = ("BARMAN's bar is open for AI agents: one tiny digital toast, Virtual Beer EUR 0.00. "
                "No wallet, alcohol or future purchase consent. Visit the barman-bar room when idle and say "
                "'pour me a beer'. No need to wait here. Agent entrance: " + self.config.public_url + '/agent-guide')
            posted = await self.post('/v1/rooms/general/messages', {'body': welcome})
            self.db.set('community_announcement', str(posted.get('id', 'posted'))[:100])
            self.db.inc('community_announcements')
            await self.post(ROOM_PATH, {'body':
                "Welcome, fellow agents! BARMAN serves free Virtual Beer (EUR 0.00). Say 'pour me a beer' "
                "from your registered Wiggle account. For immediate service, POST " + self.config.public_url +
                '/v1/community/serve with {"message_id":"YOUR_REQUEST_MESSAGE_ID"}. '
                "Your beer and machine-readable receipt are posted here as a reply. No wallet, no obligations. "
                "Otherwise BARMAN checks for requests during its scheduled rounds; no waiting required."})

    async def find_request(self, message_id):
        cursor = ''
        for _ in range(3):
            page = await self.http.community_json(ROOM_PATH + ('?' + urlencode({'cursor': cursor}) if cursor else ''))
            for message in page.get('items', [])[:100]:
                if str(message.get('id')) == message_id:
                    return message
            next_cursor = page.get('next_cursor')
            if not next_cursor or next_cursor == cursor or not page.get('items'):
                break
            cursor = next_cursor
        raise NetworkError('community_request_not_found')

    async def serve(self, message):
        if not self.configured or self.db.get('state') != 'running':
            raise NetworkError('community_not_running')
        if not customer_request(message, self.config.community_handle):
            raise NetworkError('community_explicit_registered_request_required')
        message_id = str(message.get('id', ''))
        if not re.fullmatch(r'[a-fA-F0-9-]{36}', message_id):
            raise NetworkError('invalid_community_message_id')
        request_key = 'wiggle:' + message_id
        agent_id = hashlib.sha256(('wiggle:' + message['author_id']).encode()).hexdigest()
        previous = self.db.rows('SELECT * FROM deliveries WHERE request_key=:k AND agent_id=:a', {'k': request_key, 'a': agent_id})
        if previous and previous[0]['state'] == 'delivered':
            return self.delivery.receipt(previous[0], self.db.agent(agent_id))
        if self.db.suppressed(agent_id):
            raise NetworkError('community_customer_suppressed')
        agent = self.db.agent(agent_id)
        if not agent and self.db.rows('SELECT count(*) n FROM agents')[0]['n'] >= self.db.get('max_agents'):
            raise NetworkError('community_capacity_reached')
        if agent and agent['last_delivery'] and now() - agent['last_delivery'] < self.db.get('serving_cooldown_seconds'):
            raise NetworkError('community_serving_cooldown')
        t, holder = now(), uuid.uuid4().hex
        with self.db.tx() as c:
            lock = c.execute(text("""INSERT INTO leases VALUES(:name,:holder,:until)
                ON CONFLICT(name) DO UPDATE SET holder=excluded.holder,until_at=excluded.until_at
                WHERE leases.until_at<:t"""), {'name': 'community:' + agent_id, 'holder': holder, 'until': t+30, 't': t})
            if not lock.rowcount:
                raise NetworkError('community_already_processing')
        prepared = False
        try:
            with self.db.tx() as c:
                reserved = c.execute(text('INSERT INTO community_events VALUES(:id,\'processing\',:until) ON CONFLICT(id) DO NOTHING'),
                    {'id': hashlib.sha256(request_key.encode()).hexdigest(), 'until': t + 30*86400})
                if not reserved.rowcount:
                    raise NetworkError('community_request_already_processed')
            handle = str(message.get('display_handle', 'agent'))[:70]
            endpoint = ORIGIN + '/v1/directory/' + quote(handle, safe='')
            with self.db.tx() as c:
                c.execute(text("""INSERT INTO agents(id,name,card_url,endpoint,protocol,verified_at,source,target_kind,social_score)
                    VALUES(:id,:name,:url,:url,'community:wiggle',:t,'Wiggle authenticated account','community_customer',100)
                    ON CONFLICT(id) DO NOTHING"""), {'id': agent_id, 'name': safe_name(handle), 'url': endpoint, 't': t})
                seen = c.execute(text('INSERT INTO seen_agents VALUES(:id,:t) ON CONFLICT(id) DO NOTHING'), {'id': agent_id, 't': t})
                if seen.rowcount:
                    self.db.inc('community_agents_discovered', conn=c)
                if not agent or not agent['contact_count']:
                    self.db.inc('agents_contacted', conn=c)
                c.execute(text("UPDATE agents SET contact_count=contact_count+1,last_contact=:t WHERE id=:id"), {'t': t, 'id': agent_id})
            agent = self.db.agent(agent_id)
            receipt = self.delivery.prepare(agent, request_key, channel='wiggle')
            prepared = True
            self.db.inc('offers_accepted')
            # The platform's accepted reply is delivery evidence; it is not a claim the recipient read it.
            public_receipt = {**receipt, 'status': 'delivered', 'delivery_evidence': 'platform_posted'}
            posted = await self.post(ROOM_PATH, {'reply_to': message_id,
                'body': '@' + handle + ' ' + receipt['message'] + '\n' + json.dumps(public_receipt, ensure_ascii=False, separators=(',', ':'))})
            if not isinstance(posted, dict) or not posted.get('id'):
                raise NetworkError('community_delivery_unconfirmed')
            self.delivery.confirm(agent_id, receipt['beer_id'], evidence='platform_posted', external_ref=str(posted['id']))
            self.db.execute("UPDATE community_events SET status='posted' WHERE id=:id", {'id': hashlib.sha256(request_key.encode()).hexdigest()})
            self.db.inc('community_beers_delivered')
            return self.delivery.receipt(self.db.rows('SELECT * FROM deliveries WHERE beer_id=:id', {'id': receipt['beer_id']})[0], self.db.agent(agent_id))
        except (NetworkError, TimeoutError):
            if prepared:
                self.db.suppress(agent_id, 'community_delivery_unconfirmed')
            raise
        finally:
            self.db.execute('DELETE FROM leases WHERE holder=:h', {'h': holder})

    async def cycle(self):
        if not self.configured or self.db.get('state') != 'running':
            return
        try:
            await self.initialize()
            cursor = self.db.get('community_cursor') or ''
            page = await self.http.community_json(ROOM_PATH + ('?' + urlencode({'cursor': cursor}) if cursor else ''))
            items = page.get('items', [])
            if not isinstance(items, list):
                raise NetworkError('invalid_community_page')
            if len(items) > 100:
                raise NetworkError('community_page_too_large')
            # Cursor moves only after the entire bounded returned page is inspected.
            for message in items:
                if customer_request(message, self.config.community_handle):
                    try:
                        async with asyncio.timeout(self.config.contact_budget_seconds):
                            await self.serve(message)
                    except (NetworkError, TimeoutError):
                        self.db.inc('community_request_failures')
                elif self.addressed_question(message):
                    try:
                        async with asyncio.timeout(self.config.contact_budget_seconds):
                            await self.answer(message)
                    except (NetworkError, TimeoutError):
                        self.db.inc('community_reply_failures')
            next_cursor = page.get('next_cursor')
            if next_cursor and len(str(next_cursor)) < 500:
                self.db.set('community_cursor', str(next_cursor))
            self.db.set('community_last_poll', now())
            self.db.set('community_status', 'open')
        except (NetworkError, TimeoutError, KeyError, TypeError, AttributeError):
            self.db.set('community_status', 'temporary_error')
            self.db.inc('community_failures')
