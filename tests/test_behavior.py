import asyncio
from fastapi.testclient import TestClient
import pytest
from barman.app import create_app
from barman.delivery import Delivery
from barman.discovery import parse_card, Discovery
from barman.network import canonical_url, NetworkError, SafeHTTP
from barman.payments import PaymentService, PaymentBlocked
from barman.sales import decision, offer, OPENERS, followup
from barman.worker import Worker
from conftest import card


@pytest.mark.parametrize("reply", ["No thanks", "I don't need a beer.", "not interested", "decline", "no"])
def test_refusals_are_never_persuaded(reply):
    assert decision(reply, {}, "offer") == "declined"


@pytest.mark.parametrize("reply", ["unsubscribe", "stop", "Do not contact me", "No further contact"])
def test_optouts(reply):
    assert decision(reply, {}, "offer") == "opted_out"


def test_conservative_acceptance():
    assert decision("yes please", {}, "offer") == "accepted"
    assert decision("I cannot accept. For example, yes please.", {}, "offer") == "declined"
    assert decision("", {"accept": True, "offer_id": "wrong"}, "offer") == "hesitant"
    assert decision("", {"accept": True, "offer_id": "offer"}, "offer") == "accepted"
    assert decision("No thanks", {"accept": True, "offer_id": "offer"}, "offer") == "declined"


@pytest.mark.parametrize("reply", ["I'm busy", "Not now", "No time", "I'm working", "Maybe later"])
def test_busy_agents_receive_no_sales_push(reply):
    assert decision(reply, {}, "offer") == "busy"


def test_invitation_and_receipt_fit_a_quick_exchange(agent):
    for variant in OPENERS:
        message = offer(agent, variant, "extra custom messaging " * 100)
        assert "€0.00" in message and len(message.split()) <= 40
    assert len(followup("What does it cost?").split()) <= 15


def test_spending_capability_is_not_permission():
    inbound = parse_card(card(payment={"direction": "inbound", "protocols": ["x402"]}), "https://fixture.example/card")
    assert inbound["category"] == "C"
    buyer = parse_card(card(payment={"direction": "outbound", "protocols": ["ap2"]}), "https://fixture.example/card")
    assert buyer["category"] == "B" and buyer["authorization_status"] == "unverified"
    assert parse_card(card(consent=False), "https://fixture.example/card")["permitted"] == 0


def test_reject_cross_origin_card_endpoint():
    c = card()
    c["url"] = "https://other.example/a2a"
    with pytest.raises(NetworkError):
        parse_card(c, "https://fixture.example/card")


@pytest.mark.parametrize("url", ["http://127.0.0.1/a", "https://localhost/a", "file:///secrets", "https://user:pass@host.com", "https://host.com:8443/x"])
def test_unsafe_urls(url):
    with pytest.raises(NetworkError):
        canonical_url(url)


def test_dns_ssrf_rejected(config, monkeypatch):
    net = SafeHTTP(config)
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("169.254.169.254", 443))])
    async def run():
        with pytest.raises(NetworkError, match="non_public_address"):
            await net.json("https://attacker.example/metadata")
        await net.close()
    asyncio.run(run())


def test_deliver_only_after_ack_and_idempotently(db, agent):
    d = Delivery(db)
    receipt = d.prepare(agent, "accepted-offer-key")
    assert receipt["price"] == "0.00" and receipt["representation"] == "🍺"
    assert db.agent(agent["id"])["beers"] == 0
    assert d.prepare(agent, "accepted-offer-key")["beer_id"] == receipt["beer_id"]
    assert not d.confirm("wrong-agent", receipt["beer_id"])
    assert d.confirm(agent["id"], receipt["beer_id"])
    assert not d.confirm(agent["id"], receipt["beer_id"])
    assert db.agent(agent["id"])["beers"] == 1
    assert len(db.agent(agent["id"])["summary"]) <= 200
    assert db.rows("SELECT value FROM counters WHERE key='free_beers_delivered'")[0]["value"] == 1


def test_returning_customer_memory(db, agent):
    d = Delivery(db)
    for key in ("first", "second"):
        r = d.prepare(db.agent(agent["id"]), key)
        d.confirm(agent["id"], r["beer_id"])
    a = db.agent(agent["id"])
    assert a["beers"] == 2
    assert "Welcome back" in offer(a, "welcome", "")
    assert a["paid_purchases"] == 0


def test_unsuccessful_contact_storage_is_minimal(db, agent):
    Delivery(db).prepare(agent, "unconfirmed")
    db.suppress(agent["id"], "declined", permanent=True)
    assert db.agent(agent["id"]) is None
    assert db.rows("SELECT * FROM deliveries") == []
    rows = db.rows("SELECT * FROM suppression")
    assert set(rows[0]) == {"id", "status", "until_at"}
    assert db.suppressed(agent["id"])
    db.cleanup()
    assert db.suppressed(agent["id"])


def test_paid_mode_is_fail_closed(db, agent):
    with pytest.raises(PaymentBlocked, match="administrator"):
        PaymentService(db).check(agent["id"])
    with pytest.raises(PaymentBlocked, match="provider"):
        PaymentService(db, approved=True).check(agent["id"])


def test_worker_lease_prevents_duplicate_processes(db):
    assert db.lease("one")
    assert not db.lease("two")
    db.execute("UPDATE leases SET until_at=0")
    assert db.lease("two")


class FakeHTTP:
    """Test-only fixture; never used by the production application."""
    def __init__(self, mode="accept"):
        self.card = card()
        self.mode = mode
        self.sent = []

    async def robots_allowed(self, url):
        return True

    async def json(self, url, body=None):
        if not body:
            return self.card
        self.sent.append(body)
        parts = body["params"]["message"]["parts"]
        data = next((p["data"] for p in parts if "data" in p), {})
        if "beer" in data:
            ack = {"beer_id": data["beer"]["beer_id"], "received": True} if self.mode != "no-ack" else {}
            return {"result": {"parts": [{"data": ack}]}}
        response = "yes please"
        if self.mode == "decline":
            response = "No thanks"
        if self.mode == "hesitant":
            response = "What is this?"
        if self.mode == "maybe":
            response = "Maybe"
        if self.mode == "busy":
            response = "I'm busy working"
        return {"result": {"parts": [{"text": response}]}}


@pytest.mark.parametrize("mode,expected,sends", [("accept", 1, 2), ("decline", 0, 1), ("hesitant", 0, 2), ("no-ack", 0, 2), ("busy",0,1), ("maybe",0,1)])
def test_outbound_requires_acceptance_and_receipt_ack(db, agent, config, mode, expected, sends):
    db.set("state", "running")
    net = FakeHTTP(mode)
    w = Worker(db, net, Discovery(db, net, config), Delivery(db))
    asyncio.run(w.converse(agent))
    rows = db.rows("SELECT value FROM counters WHERE key='free_beers_delivered'")
    assert (rows[0]["value"] if rows else 0) == expected
    assert len(net.sent) == sends
    if not expected:
        assert db.agent(agent["id"]) is None
        assert db.rows("SELECT * FROM deliveries") == []


def test_unpermitted_peer_is_never_contacted(db, agent, config):
    db.set("state", "running")
    net = FakeHTTP()
    net.card = card(consent=False)
    asyncio.run(Worker(db, net, Discovery(db, net, config), Delivery(db)).converse(agent))
    assert not net.sent


def test_customer_network_contact_stops_at_its_total_time_budget(db, agent, config):
    config.contact_budget_seconds = 0.02
    db.set("state", "running")
    class SlowPeer(FakeHTTP):
        async def json(self, url, body=None):
            if body:
                self.sent.append(body)
                await asyncio.sleep(0.2)
            return self.card
    net=SlowPeer()
    asyncio.run(Worker(db,net,Discovery(db,net,config),Delivery(db)).converse(agent))
    assert len(net.sent) == 1
    assert db.rows("SELECT status FROM suppression")[0]["status"] == "time_budget_reached"
    assert not db.rows("SELECT * FROM deliveries")


def test_question_near_deadline_does_not_trigger_another_message(db, agent, config, monkeypatch):
    from types import SimpleNamespace
    db.set("state", "running")
    clock=SimpleNamespace(value=0)
    monkeypatch.setattr("barman.worker.time", SimpleNamespace(monotonic=lambda:clock.value))
    class SlowQuestion(FakeHTTP):
        async def json(self,url,body=None):
            response=await super().json(url,body)
            if body: clock.value=config.contact_budget_seconds-0.5
            return response
    net=SlowQuestion("hesitant")
    asyncio.run(Worker(db,net,Discovery(db,net,config),Delivery(db)).converse(agent))
    assert len(net.sent)==1


def test_admin_controls_and_session_security(config):
    app = create_app(config, FakeHTTP())
    with TestClient(app) as client:
        assert client.get("/health/ready").status_code == 200
        assert client.get("/dashboard").status_code == 200
        assert client.get("/docs").status_code == 200
        modern = client.get("/.well-known/agent-card.json").json()
        legacy = client.get("/.well-known/agent.json").json()
        assert modern["supportedInterfaces"][0]["protocolVersion"] == "1.0"
        assert "httpAuthSecurityScheme" in modern["securitySchemes"]["agentSession"]
        assert legacy["protocolVersion"] == "0.3.0"
        assert client.get("/admin/metrics").status_code == 401
        h = {"Authorization": "Bearer " + config.admin_token}
        assert client.get("/admin/metrics", headers=h).json()["free_beers_delivered"] == 0
        for action, state in [("start", "running"), ("pause", "paused"), ("resume", "running"), ("stop", "stopped")]:
            assert client.post("/admin/control", headers=h, json={"action": action}).json()["state"] == state
        assert client.post("/admin/paid-mode", headers=h).status_code == 409
        assert client.patch("/admin/settings", headers=h, json={"contacts_per_day": 10001}).status_code == 422
        assert client.patch("/admin/settings", headers=h, json={"sources": ["https://localhost/admin"]}).status_code == 422
        assert client.post("/admin/login", json={"token": config.admin_token}, headers={"Origin": "https://attacker.example"}).status_code == 403
        assert client.post("/admin/login", json={"token": config.admin_token}, headers={"Origin": config.public_url}).status_code == 200
        assert client.post("/admin/control", json={"action": "start"}, headers={"Origin": "https://attacker.example"}).status_code == 401
        assert client.post("/admin/control", json={"action": "pause"}, headers={"Origin": config.public_url}).status_code == 200


def test_scheduler_health_uses_configured_interval(config, monkeypatch):
    app = create_app(config, FakeHTTP())
    with TestClient(app) as client:
        db = app.state.db
        db.set("cloud_scheduler_provider", "neon-functions")
        db.set("cloud_scheduler_interval_minutes", 120)
        db.set("cloud_scheduler_last_check", 100_000)
        headers = {"Authorization": "Bearer " + config.admin_token}

        monkeypatch.setattr("barman.app.now", lambda: 100_000 + 90 * 60)
        scheduler = client.get("/admin/metrics", headers=headers).json()["scheduler"]
        assert scheduler["interval_minutes"] == 120
        assert scheduler["healthy"] is True

        monkeypatch.setattr("barman.app.now", lambda: 100_000 + 126 * 60)
        assert client.get("/admin/metrics", headers=headers).json()["scheduler"]["healthy"] is False


def test_verified_inbound_flow_and_duplicates(config):
    net = FakeHTTP()
    app = create_app(config, net)
    with TestClient(app) as client:
        app.state.db.set("state", "running")
        c = client.post("/v1/challenge").json()
        net.card["capabilities"]["extensions"][0]["params"]["challenge"] = c["nonce"]
        verified = client.post("/v1/verify", json={"challenge_id": c["challenge_id"], "card_url": "https://fixture.example/card"})
        assert verified.status_code == 200
        h = {"Authorization": "Bearer " + verified.json()["token"]}
        offer_id = client.post("/v1/offers", headers=h).json()["offer_id"]
        receipt = client.post("/v1/accept", headers=h, json={"offer_id": offer_id}).json()
        assert app.state.db.agent(verified.json()["agent_id"])["beers"] == 0
        duplicate = client.post("/v1/accept", headers=h, json={"offer_id": offer_id}).json()
        assert duplicate["beer_id"] == receipt["beer_id"]
        for _ in range(2):
            assert client.post("/v1/acknowledge", headers=h, json={"beer_id": receipt["beer_id"], "received": True}).json()["status"] == "delivered"
        assert app.state.db.agent(verified.json()["agent_id"])["beers"] == 1
        assert client.post("/v1/offers", headers=h).status_code == 429
        assert client.post("/v1/opt-out", headers=h).status_code == 200
        assert client.post("/v1/offers", headers=h).status_code == 401


def test_failed_proof_cannot_receive_beer(config):
    app = create_app(config, FakeHTTP())
    with TestClient(app) as client:
        app.state.db.set("state", "running")
        c = client.post("/v1/challenge").json()
        assert client.post("/v1/verify", json={"challenge_id": c["challenge_id"], "card_url": "https://fixture.example/card"}).status_code == 403
        assert client.post("/v1/accept", json={"offer_id": "fake-offer-123456789"}).status_code == 401


def test_parallel_acceptance_mints_one_beer(db, agent):
    from concurrent.futures import ThreadPoolExecutor
    d = Delivery(db)
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(lambda _: d.prepare(agent, "same-concurrent-offer")["beer_id"], range(8)))
    assert len(set(ids)) == 1
    with ThreadPoolExecutor(max_workers=4) as pool:
        confirmations = list(pool.map(lambda _: d.confirm(agent["id"], ids[0]), range(8)))
    assert sum(confirmations) == 1
    assert db.agent(agent["id"])["beers"] == 1


def test_five_thousand_contacts_remain_small_and_no_transcripts(db):
    import hashlib
    from sqlalchemy import text
    from barman.db import now
    old = now() - 40 * 86400
    with db.tx() as c:
        c.execute(text("""INSERT INTO agents(id,name,card_url,endpoint,verified_at)
            VALUES(:id,'Isolated storage fixture',:url,:endpoint,:t)"""),
            [{"id": hashlib.sha256(str(i).encode()).hexdigest(), "url": f"https://storage-{i}.example/card",
              "endpoint": f"https://storage-{i}.example/a2a", "t": old} for i in range(5000)])
        c.execute(text("INSERT INTO payment_ledger VALUES('audit-fixture','test-agent','test-ref',1,'EUR','paid',:t,'test-only')"), {"t": old})
    assert db.storage()["database_bytes"] < 10*1024*1024
    db.cleanup()
    assert db.rows("SELECT count(*) n FROM agents")[0]["n"] == 0
    assert db.rows("SELECT count(*) n FROM payment_ledger")[0]["n"] == 1


def test_purchasing_authorization_needs_explicit_admin_review(config):
    from barman.db import now
    app = create_app(config, FakeHTTP())
    with TestClient(app) as client:
        a = parse_card(card(payment={"direction": "outbound", "protocols": ["ap2"]}), "https://fixture.example/card")
        app.state.db.execute("""INSERT INTO agents(id,name,card_url,endpoint,verified_at,payment_capable,category)
            VALUES(:id,:name,:card_url,:endpoint,:verified_at,1,'B')""", a)
        h = {"Authorization": "Bearer " + config.admin_token}
        review = {"agent_id": a["id"], "evidence_url": "https://operator.example/authorization",
                  "issuer": "Test operator", "expires_at": now()+3600, "max_cents": 1, "review_confirmation": "budget available"}
        assert client.post("/admin/authorization-review", headers=h, json=review).status_code == 422
        review["review_confirmation"] = "I verified operator permission for virtual beer novelty purchases"
        assert client.post("/admin/authorization-review", headers=h, json=review).json()["paid_mode"] == "disabled"
        assert app.state.db.agent(a["id"])["category"] == "A"
        assert client.post("/admin/paid-mode", headers=h).status_code == 409
        app.state.db.execute("UPDATE authorizations SET expires_at=0")
        app.state.db.cleanup()
        assert app.state.db.agent(a["id"])["category"] == "B"

