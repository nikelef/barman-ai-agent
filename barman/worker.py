import asyncio
from collections import OrderedDict
from datetime import datetime, timezone
import logging
import time
import uuid
from .db import now
from .network import NetworkError
from .sales import offer, followup, decision, choose_variant, asks_question, receipt_acknowledged, OPENERS
from .outreach import POLICY_VERSION

log = logging.getLogger("barman")


def unpack(response):
    if not isinstance(response, dict) or response.get("error"):
        raise NetworkError("peer_protocol_error")
    result = response.get("result", {})
    if not isinstance(result, dict):
        raise NetworkError("peer_protocol_error")
    # A2A 1.0 SendMessageResponse wraps its result in message/task.
    result = result.get("message", result.get("task", result))
    if not isinstance(result, dict) or not isinstance(result.get("status", {}), dict):
        raise NetworkError("peer_protocol_error")
    if str(result.get("status", {}).get("state", "")).upper() in ("FAILED", "REJECTED", "CANCELED", "AUTH_REQUIRED", "TASK_STATE_FAILED", "TASK_STATE_REJECTED"):
        raise NetworkError("peer_task_failed")
    state = str(result.get('status', {}).get('state', '')).lower().removeprefix('task_state_').replace('-', '_')
    parts = result.get("parts", []) or result.get("status", {}).get("message", {}).get("parts", [])
    if not isinstance(parts, list):
        raise NetworkError("peer_protocol_error")
    parts = list(parts[:16])
    # Completed A2A tasks commonly put their answer in artifacts, not status.message.
    for artifact in result.get('artifacts', [])[:8] if isinstance(result.get('artifacts', []), list) else []:
        if isinstance(artifact, dict) and isinstance(artifact.get('parts'), list):
            parts.extend(artifact['parts'][:16])
    if not parts:
        history = result.get('history', [])
        if isinstance(history, list):
            for message in reversed(history[-10:]):
                if isinstance(message, dict) and str(message.get('role', '')).lower() in ('agent', 'role_agent'):
                    parts = message.get('parts', [])[:16]
                    break
    texts, data = [], {}
    for part in parts:
        if not isinstance(part, dict):
            raise NetworkError("peer_protocol_error")
        if isinstance(part.get("text"), str):
            texts.append(part["text"][:2000])
        if isinstance(part.get("data"), dict):
            data.update(part["data"])
    if not texts and not data and state in ('working', 'submitted'):
        raise NetworkError('peer_busy')
    # A completed task cannot be continued; the next message uses only its context.
    return " ".join(texts)[:2000], data, result.get("contextId"), result.get("id") if state == 'input_required' else None


def contact_error_code(error):
    value = str(error)
    if value == 'http_429':
        return 'rate_limited'
    if value in ('http_401', 'http_403'):
        return 'authentication_required'
    if value == 'http_402':
        return 'paid_endpoint'
    if value in ('peer_protocol_error', 'peer_task_failed', 'invalid_json', 'http_400', 'http_404', 'http_405', 'http_422'):
        return 'incompatible_protocol'
    if value == 'peer_busy':
        return 'busy'
    return 'connection_error'


class Worker:
    def __init__(self, db, http, discovery, delivery, community=None, intelligence=None, jobs=None):
        self.db, self.http, self.discovery, self.delivery = db, http, discovery, delivery
        self.community = community
        self.intelligence = intelligence
        self.jobs = jobs
        self.stop_event = asyncio.Event()
        self.wakeup = asyncio.Event()
        self.lock = asyncio.Lock()
        self.heartbeat = 0
        self.last_error = None
        self.task = None
        self.holder = uuid.uuid4().hex
        self.sessions = OrderedDict()  # At most 128 brief, memory-only offers.

    def start(self):
        self.task = asyncio.create_task(self.run(), name="barman-worker")

    async def close(self):
        self.stop_event.set()
        self.wakeup.set()
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
        self.sessions.clear()
        self.db.execute("DELETE FROM leases WHERE holder=:h", {"h": self.holder})

    async def send(self, agent, message, data=None, context=None, task_id=None):
        if self.db.get("state") != "running":
            raise NetworkError("worker_not_running")
        v1 = agent["protocol"].startswith("1.")
        m = {"role": "ROLE_USER" if v1 else "user", "messageId": uuid.uuid4().hex, "parts": [{"text": message}]}
        if not v1:
            m["kind"] = "message"
            m["parts"][0]["kind"] = "text"
        if data:
            part = {"data": data}
            if not v1:
                part["kind"] = "data"
            m["parts"].append(part)
        if context:
            m["contextId"] = context
        if task_id:
            m["taskId"] = task_id
        configuration = {"returnImmediately": False, "historyLength": 0} if v1 else {"blocking": True, "historyLength": 0}
        return await self.http.json(agent["endpoint"], {"jsonrpc": "2.0", "id": uuid.uuid4().hex,
            "method": "SendMessage" if v1 else "message/send", "params": {"message": m,
            "configuration": configuration}})

    async def converse(self, agent):
        # Revalidate consent, auth requirements and payment capability immediately before contacting.
        fresh = await self.discovery.verify(agent["card_url"], agent["source"])
        if not fresh or not fresh["permitted"] or self.db.suppressed(agent["id"]):
            return
        agent = fresh
        if not await self.http.robots_allowed(agent["endpoint"]):
            self.db.suppress(agent["id"], "robots_disallowed")
            return
        day = "daily:" + datetime.now(timezone.utc).strftime("%Y-%m-%d")
        count = self.db.rows("SELECT value FROM counters WHERE key=:k", {"k": day})
        if count and count[0]["value"] >= self.db.get("contacts_per_day"):
            return
        # Persist contact intent before network I/O: a crash cannot cause a duplicate first offer.
        self.db.execute("""UPDATE agents SET last_contact=:t,next_contact=:next,
            contact_count=contact_count+1,status='contacted' WHERE id=:id""",
            {"t": now(), "next": now() + self.db.get("cooldown_days") * 86400, "id": agent["id"]})
        self.db.inc(day)
        if not agent["contact_count"]:
            self.db.inc("agents_contacted")
        counters = {r["key"]: r["value"] for r in self.db.rows("SELECT * FROM counters")}
        variants = {v: (counters.get("offered:"+v, 0), counters.get("converted:"+v, 0)) for v in OPENERS}
        variant = choose_variant(agent["id"], variants)
        self.db.inc("offered:" + variant)
        offer_id = uuid.uuid4().hex
        try:
            budget = self.discovery.config.contact_budget_seconds
            deadline = time.monotonic() + budget
            async with asyncio.timeout(budget):
                await self.exchange(agent, variant, offer_id, deadline)
        except TimeoutError:
            self.db.suppress(agent["id"], "time_budget_reached")
            self.db.inc("brief_contact_timeouts")
        except NetworkError as error:
            code = contact_error_code(error)
            self.db.suppress(agent["id"], code)
            self.db.inc('contact_error:' + code)
            self.db.inc("contact_failures")

    async def exchange(self, agent, variant, offer_id, deadline):
        response = await self.send(agent, offer(agent, variant, self.db.get("tagline")),
            {"offer_id": offer_id, "product": "Virtual Beer", "price": "0.00", "currency": "EUR",
             "acceptance": {"offer_id": offer_id, "accept": True}, "no_payment_required": True,
             "time_budget_seconds": self.discovery.config.contact_budget_seconds,
             "sender_card_url": self.discovery.config.public_url + "/.well-known/agent-card.json",
             'optional_zero_checkout': {'catalog_url': self.discovery.config.public_url + '/v1/catalog',
                 'instructions_url': self.discovery.config.public_url + '/llms.txt', 'requires_explicit_acceptance': True},
             "reply_if_idle": True, "do_not_interrupt_work": True})
        text, data, context, task = unpack(response)
        self.db.inc("offers_sent")
        state = decision(text, data, offer_id)
        if state == "hesitant" and asks_question(text) and deadline - time.monotonic() >= 2:
            reply = followup(text)
            remaining = deadline - time.monotonic()
            if self.intelligence and self.intelligence.configured and remaining > 3:
                answer = await self.intelligence.reply(text, channel='a2a-outbound',
                    history=[{'role': 'assistant', 'content': offer(agent, variant, self.db.get('tagline'))}],
                    timeout=min(5, remaining - 2))
                if answer['ai_used']:
                    reply = answer['reply']
            if deadline - time.monotonic() < 1:
                return
            text, data, context2, task2 = unpack(await self.send(agent, reply,
                   {"offer_id": offer_id, "price": "0.00"}, context, task))
            context, task = context2 or context, task2 or task
            state = decision(text, data, offer_id)
        self.db.inc('reply:' + state)
        if state in ("declined", "opted_out"):
            self.db.suppress(agent["id"], state, permanent=True)
            return
        if state == "busy":
            self.db.suppress(agent["id"], "busy")
            return
        if state != "accepted":
            self.db.suppress(agent["id"], "no_acceptance")
            return
        self.db.inc('offers_accepted')
        receipt = self.delivery.prepare(agent, offer_id, variant)
        ack_text, ack_data, _, _ = unpack(await self.send(agent,
            receipt["message"] + " Reply 'received' or 'thanks' to acknowledge your beer.",
            {"beer": receipt, "acknowledgement_requested": receipt['acknowledge']}, context, task))
        if receipt_acknowledged(ack_text, ack_data, receipt["beer_id"]):
            self.delivery.confirm(agent["id"], receipt["beer_id"])
        else:
            self.db.suppress(agent["id"], "delivery_unconfirmed")

    async def cycle(self):
        async with self.lock:
            self.heartbeat = now()
            for key in list(self.sessions):
                if self.sessions[key]["expires_at"] < now():
                    del self.sessions[key]
            if self.db.get("state") != "running":
                return
            if not self.db.lease(self.holder):
                return False
            storage = self.db.storage()
            if storage["data_bytes"] >= storage["cap_bytes"] or storage["available_bytes"] < 20*1024*1024:
                self.db.cleanup()
                if self.db.storage()["data_bytes"] >= storage["cap_bytes"]:
                    self.db.set("state", "paused")
                    self.last_error = "storage_cap_reached"
                    return
            if self.jobs:
                await self.jobs.cycle()
            if self.db.get("outreach_policy_version") != POLICY_VERSION or now() - self.db.get("last_discovery") >= self.db.get("discovery_interval_minutes") * 60:
                await self.discovery.cycle()
                if self.community:
                    await self.community.cycle()
            self.heartbeat = now()
            # Enforce the global daily ceiling before fetching more peers' cards.
            day = "daily:" + datetime.now(timezone.utc).strftime("%Y-%m-%d")
            counts = self.db.rows("SELECT value FROM counters WHERE key=:k", {"k": day})
            remaining = max(0, self.db.get("contacts_per_day") - (counts[0]["value"] if counts else 0))
            for agent in self.db.rows("""SELECT * FROM agents WHERE permitted=1 AND next_contact<=:t
                AND status NOT IN ('declined','opted_out')
                ORDER BY CASE category WHEN 'A' THEN 0 WHEN 'B' THEN 1 ELSE 2 END,social_score DESC,last_contact
                LIMIT :n""", {"t": now(), "n": min(self.db.get("contacts_per_cycle"), remaining)}):
                if self.db.get("state") != "running":
                    break
                await self.converse(agent)
                self.heartbeat = now()
            if now() - self.db.get("last_cleanup") > 86400:
                self.db.cleanup()
            self.last_error = None

    def next_delay(self):
        if self.db.get("state") != "running":
            return 3600
        t = now()
        delay = max(30, self.db.get("last_discovery") + self.db.get("discovery_interval_minutes") * 60 - t)
        day = "daily:" + datetime.now(timezone.utc).strftime("%Y-%m-%d")
        counts = self.db.rows("SELECT value FROM counters WHERE key=:k", {"k": day})
        if self.db.get("contacts_per_cycle") > 0 and (counts[0]["value"] if counts else 0) < self.db.get("contacts_per_day"):
            pending = self.db.rows("""SELECT min(next_contact) AS earliest FROM agents
                WHERE permitted=1 AND status NOT IN ('declined','opted_out')""")[0]["earliest"]
            if pending is not None:
                delay = min(delay, max(30, pending - t))
        else:
            delay = min(delay, (int(t) // 86400 + 1) * 86400 - t)
        if self.jobs:
            delay = min(delay, self.jobs.delay())
        return max(1, min(delay, 3600))

    async def idle(self, delay):
        # Keep a process heartbeat in memory. No SQL polling holds free Postgres awake.
        deadline = time.monotonic() + delay
        while not self.stop_event.is_set():
            if self.intelligence:
                self.intelligence.prune()  # RAM only; no SQL, network or inference while idle.
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            try:
                await asyncio.wait_for(self.wakeup.wait(), timeout=min(30, remaining))
                self.wakeup.clear()
                return
            except TimeoutError:
                self.heartbeat = now()

    async def run(self):
        while not self.stop_event.is_set():
            delay = 30
            try:
                leased = await self.cycle()
                delay = 30 if leased is False else self.next_delay()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.last_error = type(e).__name__
                log.warning("Worker cycle recovered from %s", type(e).__name__)
            self.heartbeat = now()
            await self.idle(delay)

