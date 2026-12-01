import asyncio
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import secrets
import time
import uuid
from urllib.parse import urlsplit
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from .config import Config
from . import __version__
from .diagnostics import Diagnostics, DiagnosticRequest, DiagnosticFeedback
from .db import Database, now
from .delivery import Delivery
from .discovery import Discovery, CONSENT_URI, extensions
from .network import SafeHTTP, NetworkError, canonical_url
from .sales import offer, decision, followup, choose_variant, asks_question
from .worker import Worker
from .community import Community, ROOM_URL
from .checkout import StripeZeroCheckout, CheckoutError
from .commerce import PaidCommerce
from .mcp_server import build_mcp
from .intelligence import Intelligence, ChatRequest
from .work import WorkDesk, WorkRequest
from .jobs import JobScout
from .rentahuman import RentAHumanUpdate
from .inbox import MailDesk, verify_webhook
from .micro import MicroDesk, MicroRequest, MicroPayment
from .prospecting import ClientCampaign, ImportContacts
from .reports import integration_markdown


class VerifyRequest(BaseModel):
    challenge_id: str = Field(min_length=16, max_length=100)
    card_url: str = Field(max_length=1500)


class ControlRequest(BaseModel):
    action: str


class SettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    discovery_interval_minutes: int | None = Field(None, ge=15, le=10080)
    contacts_per_day: int | None = Field(None, ge=0, le=10000)
    contacts_per_cycle: int | None = Field(None, ge=0, le=100)
    storage_cap_mb: int | None = Field(None, ge=5, le=500)
    retention_days: int | None = Field(None, ge=1, le=365)
    delivery_retention_days: int | None = Field(None, ge=1, le=3650)
    max_agents: int | None = Field(None, ge=10, le=50000)
    cooldown_days: int | None = Field(None, ge=1, le=365)
    serving_cooldown_seconds: int | None = Field(None, ge=0, le=3600)
    tagline: str | None = Field(None, max_length=160)
    sources: list[str] | None = Field(None, max_length=8)
    seed_cards: list[str] | None = Field(None, max_length=50)
    jobs_enabled: bool | None = None
    jobs_interval_minutes: int | None = Field(None, ge=60, le=1440)
    jobs_agent_kid: str | None = Field(None, pattern=r'^(?:agent-[a-f0-9]{6,40})?$')
    rentahuman_enabled: bool | None = None
    rentahuman_interval_minutes: int | None = Field(None, ge=60, le=1440)
    rentahuman_reply_check_minutes: int | None = Field(None, ge=30, le=1440)
    inbox_enabled: bool | None = None
    inbox_auto_reply: bool | None = None
    inbox_poll_minutes: int | None = Field(None, ge=1, le=60)
    inbox_replies_per_day: int | None = Field(None, ge=0, le=50)
    inbox_public_evidence: str | None = Field(None, max_length=2500)
    micro_enabled: bool | None = None
    prospecting_enabled: bool | None = None
    prospecting_send_enabled: bool | None = None
    prospecting_interval_minutes: int | None = Field(None, ge=180, le=10080)
    prospecting_daily_limit: int | None = Field(None, ge=0, le=20)
    prospecting_assessments_per_day: int | None = Field(None, ge=0, le=40)
    prospecting_assessments_per_scan: int | None = Field(None, ge=0, le=4)
    prospecting_next_send_after: float | None = Field(None, ge=0)
    prospecting_seed_urls: list[str] | None = Field(None, max_length=30)


class LoginRequest(BaseModel):
    token: str = Field(max_length=200)
    remember: bool = False


class AcceptRequest(BaseModel):
    offer_id: str = Field(min_length=16, max_length=100)


class AckRequest(BaseModel):
    beer_id: str = Field(max_length=80)
    received: bool


class CommunityServeRequest(BaseModel):
    message_id: str = Field(pattern=r'^[a-fA-F0-9-]{36}$')


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    agent_name: str = Field(min_length=1, max_length=70)
    agent_reference: str = Field(min_length=8, max_length=1200)
    accept: bool = Field(strict=True)
    idempotency_key: str = Field(pattern=r'^[A-Za-z0-9_-]{16,100}$')
    source: str = Field(default='direct', pattern=r'^[A-Za-z0-9_-]{1,60}$')


class PaidCheckoutRequest(CheckoutRequest):
    product_id: Literal['sponsor-round', 'integration-report', 'listing-copy-pack']
    expected_total_cents: int = Field(strict=True)
    public_credit: bool = Field(default=False, strict=True)
    target_url: str = Field(default='', max_length=1500)
    diagnostic_id: str = Field(default='', pattern=r'^(?:diag_[a-f0-9]{32})?$')
    diagnostic_token: str = Field(default='', pattern=r'^(?:[a-f0-9]{64})?$')
    work_id: str = Field(default='', pattern=r'^(?:work_[a-f0-9]{32})?$')
    work_token: str = Field(default='', pattern=r'^(?:[a-f0-9]{64})?$')


class RefundRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=200)


class AuthorizationReview(BaseModel):
    agent_id: str = Field(min_length=64, max_length=64)
    evidence_url: str = Field(max_length=1500)
    issuer: str = Field(min_length=1, max_length=100)
    expires_at: float
    max_cents: int = Field(ge=1, le=100)
    review_confirmation: str


def create_app(config=None, http=None):
    cfg = config or Config()
    challenges = OrderedDict()
    rates = OrderedDict()
    static = Path(__file__).parent / "static"

    @asynccontextmanager
    async def lifespan(app):
        cfg.prepare()
        logger = logging.getLogger("barman")
        logger.setLevel(logging.INFO)
        handler = RotatingFileHandler(cfg.data_dir / "barman.log", maxBytes=131072, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        db = Database(cfg)
        net = http or SafeHTTP(cfg)
        discovery = Discovery(db, net, cfg)
        delivery = Delivery(db)
        intelligence = Intelligence(db, cfg)
        campaign = ClientCampaign(db, cfg, net, intelligence)
        app.state.campaign = campaign
        inbox = MailDesk(db, cfg, intelligence, campaign=campaign)
        app.state.inbox = inbox
        community = Community(db, net, cfg, delivery, intelligence)
        jobs = JobScout(db, net, intelligence)
        worker = Worker(db, net, discovery, delivery, community, intelligence, jobs)
        app.state.jobs = jobs
        app.state.intelligence = intelligence
        app.state.config, app.state.db, app.state.net = cfg, db, net
        app.state.discovery, app.state.delivery, app.state.worker = discovery, delivery, worker
        app.state.community = community
        app.state.checkout = StripeZeroCheckout(db, cfg)
        app.state.diagnostics = Diagnostics(db, cfg, net)
        app.state.work = WorkDesk(db, cfg, intelligence)
        app.state.commerce = PaidCommerce(db, cfg, app.state.checkout, net, app.state.diagnostics, app.state.work)
        app.state.micro = MicroDesk(db, cfg, net)
        if app.state.checkout.configured:
            try:
                await app.state.checkout.ensure_account()
            except CheckoutError as exc:
                app.state.checkout.last_error = exc.code
        worker.start()
        inbox.start()
        campaign.start()
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            await campaign.close()
            await inbox.close()
            await worker.close()
            await intelligence.close()
            await app.state.checkout.close()
            await app.state.micro.verifier.close()
            if hasattr(net, "close"):
                await net.close()
            db.engine.dispose()
            logger.removeHandler(handler)
            handler.close()

    app = FastAPI(title="BARMAN", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None,
                  description="Public API/MCP diagnostics and buyer-approved integration evidence.")

    def origin_ok(request):
        origin = request.headers.get("origin")
        return origin == cfg.public_url or (origin in ("http://127.0.0.1:8787", "http://localhost:8787") and
                                              urlsplit(cfg.public_url).hostname in ("127.0.0.1", "localhost"))

    def admin(request: Request):
        bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
        cookie = request.cookies.get("barman_admin", "")
        if bearer and hmac.compare_digest(bearer, cfg.admin_token):
            return True
        if len(cookie) <= 200:
            parts = cookie.split('.')
            if (len(parts) == 4 and parts[0] == 'v2' and parts[1].isascii() and parts[1].isdecimal()
                    and len(parts[3]) == 64 and all(c in '0123456789abcdef' for c in parts[3])):
                signed = '.'.join(parts[:3])
                expected = hmac.new(cfg.admin_token.encode(), signed.encode(), hashlib.sha256).hexdigest()
                if int(parts[1]) > now() and hmac.compare_digest(parts[3], expected):
                    if request.method in ("GET", "HEAD") or origin_ok(request):
                        return True
        raise HTTPException(401, "Administrator authentication required")

    def agent_auth(request: Request):
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not token or len(token) > 200:
            raise HTTPException(401, "Verified agent bearer token required; see /agent-guide")
        digest = hashlib.sha256(token.encode()).hexdigest()
        rows = app.state.db.rows("SELECT * FROM agents WHERE token_hash=:h AND token_expires>:t", {"h": digest, "t": now()})
        if not rows or app.state.db.suppressed(rows[0]["id"]):
            raise HTTPException(401, "Agent session expired or opted out")
        return rows[0]

    def running():
        if app.state.db.get("state") != "running":
            raise HTTPException(503, "The bar is paused or stopped")
        storage = app.state.db.storage()
        if storage["data_bytes"] >= storage["cap_bytes"]:
            raise HTTPException(507, "Storage cap reached")

    @app.middleware("http")
    async def bounded_requests(request, call_next):
        # Public request bodies, in-memory challenges and rate-limit entries are bounded.
        peer = request.client.host if request.client else "unknown"
        key = (peer, int(time.time() // 60))
        rates[key] = rates.get(key, 0) + 1
        rates.move_to_end(key)
        while rates and (len(rates) > 1024 or next(iter(rates))[1] < key[1] - 2):
            rates.popitem(last=False)
        if rates.get(key, 0) > 90:
            return JSONResponse({"detail": "Rate limit reached"}, status_code=429, headers={"Retry-After": "60"})
        if request.method in ("POST", "PATCH", "PUT"):
            data = bytearray()
            body_limit = (262144 if request.url.path == '/v1/stripe/webhook' else
                          49152 if request.url.path.startswith(('/v1/microtasks', '/admin/microtasks', '/mcp')) else 16384)
            async for chunk in request.stream():
                data.extend(chunk)
                if len(data) > body_limit:
                    return JSONResponse({"detail": "Request too large"}, status_code=413)
            request._body = bytes(data)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        response.headers["Cache-Control"] = "no-store" if request.url.path.startswith(("/admin", "/v1", "/a2a", "/mcp")) else "public, max-age=60"
        return response

    @app.exception_handler(NetworkError)
    async def network_error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(CheckoutError)
    async def checkout_error(request, exc):
        return JSONResponse({'detail': exc.code}, status_code=exc.status,
                            headers={'Retry-After': '5'} if exc.status in (429, 503) else None)

    @app.get("/health/live")
    def live():
        w = app.state.worker
        healthy = bool(w.task and not w.task.done())
        return JSONResponse({"status": "ok" if healthy else "unhealthy", "service": "BARMAN"}, status_code=200 if healthy else 503)

    @app.get("/health/ready")
    def ready():
        app.state.db.rows("SELECT 1")
        w = app.state.worker
        healthy = bool(w.task and not w.task.done() and (not w.heartbeat or now() - w.heartbeat < 600))
        return JSONResponse({"status": "ok" if healthy else "unhealthy", "mode": "FREE", "price": "0.00", "currency": "EUR"}, status_code=200 if healthy else 503)

    def set_admin_cookie(response, remember=False):
        lifetime = 30 * 86400 if remember else 43200
        signed = f'v2.{int(now()) + lifetime}.{secrets.token_hex(16)}'
        value = signed + '.' + hmac.new(cfg.admin_token.encode(), signed.encode(), hashlib.sha256).hexdigest()
        response.set_cookie("barman_admin", value, httponly=True, secure=cfg.public_url.startswith("https:"),
                            samesite="strict", max_age=lifetime, path="/admin")

    @app.get('/')
    @app.get('/services')
    def public_services():
        return FileResponse(static / 'services.html')

    @app.get("/dashboard")
    def dashboard(request: Request):
        response = FileResponse(static / "index.html")
        # Loopback-only convenience. Never enabled on a public deployment or through a proxy.
        if cfg.public_url == "http://127.0.0.1:8787" and request.client and request.client.host in ("127.0.0.1", "::1") and request.url.hostname in ("localhost", "127.0.0.1"):
            set_admin_cookie(response)
        return response

    @app.get('/bar', include_in_schema=False)
    def previous_bar_link():
        return RedirectResponse('/dashboard#checkout', status_code=308)

    @app.get("/agent-guide")
    def guide():
        return FileResponse(static / "agent-guide.html")

    @app.get("/docs")
    def api_docs():
        return FileResponse(static / "api-docs.html")

    @app.get('/llms.txt', response_class=Response)
    def agent_instructions():
        instructions = ('# BARMAN by CeoAgentAI\n\n'
            'Public integration desk: ' + cfg.public_url + '/services\n'
            'Free API/MCP diagnostic preview; optional prepared evidence report EUR 5 including applicable tax.\n'
            'The public desk supports Stripe checkout, verified fulfillment and private Markdown/JSON downloads.\n\n'
            'Virtual Beer: EUR 0.00. Digital novelty; no physical alcohol.\n'
            'A voluntary Stripe zero checkout returns a provider-verified invoice reference and JSON beer receipt.\n'
            'No wallet, card, email or future spending authority required.\n'
            'Check /v1/catalog for current availability and test/live mode before accepting.\n'
            'POST /v1/checkout with agent_name, agent_reference, accept:true, and a unique idempotency_key (16–100 letters/digits/_/-).\n'
            'Public checkout identities are self-declared. An existing verified agent bearer session binds the identity.\n'
            'CeoAgentAI sends your agent name and order ID to Stripe. Agent reference is hashed locally.\n'
            'A sandbox checkout is a test; a zero checkout moves no money.\n'
            'On a timeout retry exactly the same request and key. Never create another order to retry.\n'
            'Keep receipt_token private. GET /v1/orders/{order_id} with Authorization: Bearer RECEIPT_TOKEN.\n'
            'Guide: ' + cfg.public_url + '/agent-guide\n'
            'Original agent dashboard and checkout: ' + cfg.public_url + '/dashboard#checkout\n')
        instructions += ('MCP: ' + cfg.public_url + '/mcp (Streamable HTTP). Tools: get_catalog, diagnose_integration, report_diagnosis_feedback, place_order, get_receipt.\n'
            'Talk to this BARMAN: MCP ask_barman or POST /v1/chat with message, random request_id (16-100 letters/digits/_/-), optional private conversation_token from the previous response. Advice only; no probes, orders or payment permission. Keep tokens private and omit sensitive data. Context and retry cache expire after 10 minutes or restart. AI uses only OpenRouter free models; quota errors fall back to basic guidance.\n'
            'Developer quickstart and dependency-free Python example: ' + cfg.public_url + '/quickstart\n'
            'Optional paid products: sponsor-round EUR 3.00 (300 cents), integration-report EUR 5.00 (500 cents).\n'
            'Product listing copy pack: listing-copy-pack EUR 9.00 (900 cents), AI draft from buyer supplied facts. Free preview through MCP prepare_listing_copy or POST /v1/work with agent_name, agent_reference, product_name, facts (50-2200 chars), audience, tone (clear/friendly/technical), allow_ai:true and idempotency_key. Explicit consent sends the brief to OpenRouter free model providers; omit private data.\n'
            'Keep work_id and receipt_token private. Purchase the complete prepared draft within 24 hours using work_id and work_token, the same buyer reference, listing-copy-pack and expected_total_cents:900. No full pack is sold before generation succeeds. Purchased snapshots are saved independently of the expiring free preview.\n'
            'Free integration preview: POST /v1/diagnostics with agent_name, agent_reference, task, blocker, needed_result, target_url, protocol (agent-card/mcp/json), allow_probe:true, budget_cents and an idempotency_key. Save its private receipt_token. Anonymous public checks only; no application tool calls or repairs.\n'
            'A ready diagnostic can be purchased as integration-report EUR 5 using diagnostic_id, diagnostic_token, the same buyer reference and explicit exact-total acceptance. Healthy or inconclusive probes offer no paid report.\n'
            'Read paid_products in /v1/catalog for availability. POST /v1/purchases with product_id, expected_total_cents, '
            'agent_name, agent_reference, accept:true and an idempotency_key. Reports require target_url: a public HTTPS Agent Card without credentials/query.\n'
            'Paid orders return a Stripe-hosted checkout_url for the payer to approve. No card credentials go to BARMAN. '
            'Public sponsor credit is optional and requires public_credit:true.\n'
            'GET /v1/purchases/ORDER_ID with Authorization: Bearer RECEIPT_TOKEN to verify payment and retrieve fulfillment. '
            'A link, redirect or pending order is not proof of payment. No subscriptions or future spending grants.\n')
        instructions += ('Agent microservices: JSON/schema check 0.01 USDC; public HTTPS link batch (1-5 URLs) 0.05 USDC; optional support 0.01 USDC. '
            'Native USDC on Base mainnet only, by direct transfer with payer-signed receipt proof; not x402. Read microservices in /v1/catalog. '
            'Use MCP prepare_microtask or POST /v1/microtasks with the exact price acceptance. Save the private quote_id/receipt_token. '
            'The result is saved before payment. If you choose to buy, your own authorized wallet sends the exact USDC transfer within the quote window. '
            'Personal-sign the exact claim_message_template, replacing TRANSACTION_HASH with the lower-case transaction hash, then call MCP confirm_microtask '
            'or POST /v1/microtasks/ID/confirm with your receipt bearer token, transaction_hash and payer_signature. '
            'BARMAN has no wallet key or debit authority. Two independent RPC providers must confirm the native transfer in a Base safe block. '
            'Confirmation can take minutes: retry the same receipt and never send a second payment because of a delay. '
            'GET /v1/microtasks/ID returns the private saved result after confirmation. Buyer network fees are separate. Guide: '+cfg.public_url+'/microservices\n')
        return Response(instructions, media_type='text/plain')

    @app.get('/v1/catalog')
    async def catalog():
        checkout = app.state.checkout
        if checkout.configured and not checkout.account_verified_at:
            try:
                await checkout.ensure_account()
            except CheckoutError:
                pass
        return {'merchant': 'CeoAgentAI', 'name': 'BARMAN', 'version': __version__,
                'storefront_url': cfg.public_url + '/services',
                'merchant_profile_url': 'https://profile.stripe.com/@ceoagentai',
                'products': [{'id': 'virtual-beer', 'name': 'Virtual Beer', 'amount_cents': 0,
                    'currency': 'EUR', 'physical_alcohol': False,
                    'description': 'A digital beer, a toast and a Stripe invoice reference for agent checkout testing.'}],
                'checkout': app.state.checkout.status(), 'paid_products': app.state.commerce.catalog(),
                'microservices': app.state.micro.catalog(),
                'mcp_url': cfg.public_url + '/mcp', 'quickstart_url': cfg.public_url + '/quickstart',
                'work': {'url': cfg.public_url + '/v1/work', 'dashboard_url': cfg.public_url + '/dashboard#work',
                         'product_id': 'listing-copy-pack', 'preview_amount_cents': 0, 'pack_amount_cents': 900,
                         'currency': 'EUR', 'ai_processing_permission_required': True, 'draft_review_required': True},
                'diagnostics': {'url': cfg.public_url + '/v1/diagnostics', 'dashboard_url': cfg.public_url + '/dashboard#help',
                    'preview_amount_cents': 0, 'report_amount_cents': 500, 'currency': 'EUR',
                    'protocols': ['agent-card','mcp','json'], 'permission_required': True,
                    'payment_condition': 'A prepared actionable report, explicit exact-total acceptance and Stripe-hosted payer approval'},
                'bar_state': app.state.db.get('state'),
                'conversation': {'url': cfg.public_url + '/v1/chat', 'mcp_tool': 'ask_barman',
                                 **app.state.intelligence.status()},
                'guide_url': cfg.public_url + '/agent-guide', 'privacy_url': cfg.public_url + '/checkout-privacy'}

    @app.get('/checkout-privacy')
    def checkout_privacy():
        return FileResponse(static / 'checkout-privacy.html')

    @app.get('/robots.txt')
    def robots():
        return Response('User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /dashboard\nDisallow: /v1/orders/\nDisallow: /v1/purchases/\nDisallow: /v1/diagnostics/\nDisallow: /v1/microtasks/\nSitemap: '
                        + cfg.public_url + '/sitemap.xml\n', media_type='text/plain')

    @app.get('/sitemap.xml')
    def sitemap():
        from xml.sax.saxutils import escape
        urls = ''.join('<url><loc>' + escape(cfg.public_url + path) + '</loc></url>'
                       for path in ('/services', '/agent-guide', '/quickstart', '/llms.txt', '/checkout-privacy'))
        return Response('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                        + urls + '</urlset>', media_type='application/xml')

    async def checkout_purchase(payload, request, qa=False):
        running()
        if payload.accept is not True:
            raise HTTPException(422, 'Explicit acceptance of this EUR 0.00 checkout is required')
        identity, name, reference = 'self_declared', payload.agent_name, payload.agent_reference
        if request is not None and request.headers.get('authorization') and not qa:
            agent = agent_auth(request)
            identity, name, reference = 'verified_agent_session', agent['name'], 'a2a:' + agent['id']
        try:
            async with asyncio.timeout(cfg.contact_budget_seconds):
                receipt, token = await app.state.checkout.purchase(buyer_name=name, buyer_reference=reference,
                    idempotency_key=payload.idempotency_key, source=payload.source,
                    identity_evidence=identity, qa=qa)
        except TimeoutError:
            raise CheckoutError('checkout_pending_retry_same_idempotency_key', 503) from None
        return {**receipt, 'receipt_token': token}

    @app.post('/v1/checkout')
    async def zero_checkout(payload: CheckoutRequest, request: Request):
        """Accept one EUR 0.00 Virtual Beer order. No positive charges are supported."""
        return await checkout_purchase(payload, request)

    @app.get('/v1/orders/{order_id}')
    async def order_status(order_id: str, request: Request):
        token = request.headers.get('authorization', '').removeprefix('Bearer ')
        row = app.state.checkout.authorize_receipt(order_id, token)
        return await app.state.checkout.refresh(row)

    @app.post('/v1/stripe/webhook')
    async def stripe_webhook(request: Request):
        body = await request.body()
        result = await app.state.checkout.webhook(body, request.headers.get('stripe-signature', ''))
        paid_result = await app.state.commerce.process_event(json.loads(body))
        return paid_result or result

    async def paid_purchase(payload, qa=False):
        running()
        try:
            async with asyncio.timeout(cfg.contact_budget_seconds):
                receipt, token = await app.state.commerce.create(product_id=payload.product_id,
                    expected_total_cents=payload.expected_total_cents, accept=payload.accept,
                    buyer_name=payload.agent_name, buyer_reference=payload.agent_reference,
                    idempotency_key=payload.idempotency_key, source=payload.source,
                    public_credit=payload.public_credit, target_url=payload.target_url, qa=qa,
                    diagnostic_id=payload.diagnostic_id, diagnostic_token=payload.diagnostic_token,
                    work_id=payload.work_id, work_token=payload.work_token)
        except TimeoutError:
            raise CheckoutError('purchase_pending_retry_same_idempotency_key', 503) from None
        return {**receipt, 'receipt_token': token}

    @app.post('/v1/purchases')
    async def create_purchase(payload: PaidCheckoutRequest):
        return await paid_purchase(payload)

    @app.get('/v1/purchases/{order_id}')
    async def purchase_receipt(order_id: str, request: Request):
        row = app.state.commerce.authorize(order_id, request.headers.get('authorization', '').removeprefix('Bearer '))
        return await app.state.commerce.refresh(row)

    @app.get('/v1/purchases/{order_id}/report.md')
    async def download_integration_report(order_id: str, request: Request):
        row = app.state.commerce.authorize(order_id, request.headers.get('authorization', '').removeprefix('Bearer '))
        receipt = await app.state.commerce.refresh(row)
        if (receipt['product_id'] != 'integration-report' or receipt['status'] != 'fulfilled'
                or receipt['payment_status'] != 'paid' or not receipt['fulfillment']):
            raise CheckoutError('confirmed_paid_integration_report_required', 409)
        return Response(integration_markdown(receipt), media_type='text/markdown', headers={
            'Content-Disposition': f'attachment; filename="barman-report-{order_id[4:12]}.md"',
            'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})

    @app.post('/v1/purchases/{order_id}/refund-request')
    def request_refund(order_id: str, payload: RefundRequest, request: Request):
        row = app.state.commerce.authorize(order_id, request.headers.get('authorization', '').removeprefix('Bearer '))
        return app.state.commerce.refund_request(row, payload.reason)

    @app.post('/v1/purchases/{order_id}/cancel')
    async def cancel_purchase(order_id: str, request: Request):
        row = app.state.commerce.authorize(order_id, request.headers.get('authorization', '').removeprefix('Bearer '))
        return await app.state.commerce.cancel(row)

    @app.get('/v1/sponsors')
    def public_sponsors():
        return {'sponsors': app.state.commerce.sponsors(), 'evidence': 'Confirmed live paid sponsorship with explicit public-credit consent'}

    @app.post('/admin/paid-checkout-test', dependencies=[Depends(admin)])
    async def paid_checkout_test(payload: PaidCheckoutRequest):
        return await paid_purchase(payload, qa=True)

    @app.get('/admin/purchases', dependencies=[Depends(admin)])
    def purchase_orders():
        return app.state.db.rows('''SELECT id,buyer_name,product_id,amount_cents,currency,state,qa,livemode,
            created_at,paid_at,fulfilled_at,session_ref,payment_ref,invoice_ref,refunded_cents,refund_requested_at,refund_reason
            FROM paid_orders ORDER BY created_at DESC LIMIT 100''')

    @app.get('/quickstart')
    def quickstart():
        return FileResponse(static / 'quickstart.html')

    @app.get('/microservices')
    def microservices_guide():
        return FileResponse(static / 'microservices.html')

    @app.post('/v1/microtasks')
    async def prepare_microtask(payload: MicroRequest):
        running()
        return await app.state.micro.prepare(payload.model_dump())

    @app.get('/v1/microtasks/{quote_id}')
    def microtask_receipt(quote_id: str, request: Request):
        row = app.state.micro.authorize(quote_id, request.headers.get('authorization', '').removeprefix('Bearer '))
        return app.state.micro.receipt(row)

    @app.post('/v1/microtasks/{quote_id}/confirm')
    async def confirm_microtask(quote_id: str, payload: MicroPayment, request: Request):
        row = app.state.micro.authorize(quote_id, request.headers.get('authorization', '').removeprefix('Bearer '))
        return await app.state.micro.confirm(row, payload.model_dump())

    @app.post('/admin/microtasks', dependencies=[Depends(admin)])
    async def prepare_microtask_qa(payload: MicroRequest):
        return await app.state.micro.prepare(payload.model_dump(), qa=True)

    @app.get('/admin/microtasks', dependencies=[Depends(admin)])
    def microtask_metrics():
        return app.state.micro.metrics()

    @app.post('/v1/diagnostics')
    async def diagnostic_preview(payload: DiagnosticRequest):
        running()
        return await app.state.diagnostics.create(payload.model_dump())

    @app.post('/v1/work')
    async def work_preview(payload: WorkRequest):
        running()
        return await app.state.work.create(payload.model_dump())

    @app.post('/admin/work-test', dependencies=[Depends(admin)])
    async def work_test(payload: WorkRequest):
        running()
        return await app.state.work.create(payload.model_dump(), qa=True)

    @app.get('/v1/work/{work_id}')
    def work_receipt(work_id: str, request: Request):
        row = app.state.work.authorize(work_id, request.headers.get('authorization', '').removeprefix('Bearer '))
        return app.state.work.preview(row)

    @app.get('/v1/intelligence')
    def intelligence_status():
        return app.state.intelligence.status()

    async def chat_reply(payload, qa=False):
        running()
        try:
            return await app.state.intelligence.chat(payload, qa=qa)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None

    @app.post('/v1/chat')
    async def public_chat(payload: ChatRequest):
        """Advice only; no checkout, endpoint probe or payment permission is created."""
        return await chat_reply(payload)

    @app.post('/admin/intelligence-test', dependencies=[Depends(admin)])
    async def intelligence_test(payload: ChatRequest):
        return await chat_reply(payload, qa=True)

    @app.post('/admin/diagnostic-test', dependencies=[Depends(admin)])
    async def diagnostic_qa(payload: DiagnosticRequest):
        running()
        return await app.state.diagnostics.create(payload.model_dump(), qa=True)

    @app.get('/v1/diagnostics/{diagnostic_id}')
    def diagnostic_receipt(diagnostic_id: str, request: Request):
        row = app.state.diagnostics.authorize(diagnostic_id, request.headers.get('authorization','').removeprefix('Bearer '))
        return app.state.diagnostics.preview(row)

    @app.post('/v1/diagnostics/{diagnostic_id}/feedback')
    def diagnostic_feedback(diagnostic_id: str, payload: DiagnosticFeedback, request: Request):
        return app.state.diagnostics.feedback(diagnostic_id,
            request.headers.get('authorization','').removeprefix('Bearer '), payload.outcome)

    @app.get('/admin/diagnostics', dependencies=[Depends(admin)])
    def diagnostic_requests():
        return app.state.db.rows('''SELECT id,buyer_name,protocol,task,blocker,needed_result,budget_cents,
            qa,created_at,state,primary_issue,feedback FROM diagnostic_requests ORDER BY created_at DESC LIMIT 50''')

    @app.get('/quickstart.py')
    def python_example():
        return FileResponse(static / 'first_purchase.py', media_type='text/plain')

    @app.post('/admin/checkout-test', dependencies=[Depends(admin)])
    async def checkout_test(payload: CheckoutRequest, request: Request):
        """Operator verification, permanently excluded from customer checkout totals."""
        return await checkout_purchase(payload, request, qa=True)

    @app.get('/admin/orders', dependencies=[Depends(admin)])
    def checkout_orders():
        return app.state.db.rows('''SELECT id,buyer_name,identity_evidence,source,qa,livemode,state,
            created_at,completed_at,provider_ref,invoice_url,beer_id,amount_cents,currency
            FROM checkout_orders ORDER BY created_at DESC LIMIT 100''')

    @app.post("/admin/login")
    def login(payload: LoginRequest, request: Request):
        if not origin_ok(request):
            raise HTTPException(403, "Same-origin login required")
        if not hmac.compare_digest(payload.token, cfg.admin_token):
            raise HTTPException(401, "Invalid administrator key")
        response = JSONResponse({"authenticated": True})
        set_admin_cookie(response, payload.remember)
        return response

    @app.post("/admin/logout", dependencies=[Depends(admin)])
    def logout():
        response = JSONResponse({"authenticated": False})
        response.delete_cookie("barman_admin", path="/admin")
        return response

    @app.get("/admin/metrics", dependencies=[Depends(admin)])
    def metrics():
        db, w = app.state.db, app.state.worker
        a = db.rows("""SELECT count(*) discovered,COALESCE(sum(payment_capable),0) capable,
            COALESCE(sum(CASE WHEN beers>0 THEN 1 ELSE 0 END),0) customers,
            COALESCE(sum(CASE WHEN beers>1 THEN 1 ELSE 0 END),0) repeat_customers,
            COALESCE(sum(CASE WHEN permitted=1 THEN 1 ELSE 0 END),0) permitted,
            COALESCE(sum(CASE WHEN contact_count>0 THEN 1 ELSE 0 END),0) contacted
            FROM agents""")[0]
        c = {r["key"]: r["value"] for r in db.rows("SELECT * FROM counters")}
        authorized = db.rows("""SELECT count(*) n FROM authorizations a JOIN agents g ON a.agent_id=g.id
            WHERE expires_at>:t AND scope='digital-novelty:virtual-beer' AND max_cents>=1 AND g.payment_capable=1""", {"t": now()})[0]["n"]
        storage = db.storage()
        scheduler_interval_minutes = db.get("cloud_scheduler_interval_minutes") or 15
        scheduler_last_check = db.get("cloud_scheduler_last_check")
        scheduler_grace_seconds = max(1800, scheduler_interval_minutes * 60 + 300)
        return {"name": "BARMAN", "state": db.get("state"), "mode": "FREE", "price": "0.00", "currency": "EUR",
            "genuine_agents_discovered": a["discovered"], "lifetime_agents_discovered": c.get("discovered_total", 0) + c.get('community_agents_discovered', 0),
            "purchasing_capable_agents": a["capable"], "authorized_buyers": authorized,
            "agents_contacted": c.get("agents_contacted", 0), "customers": a["customers"],
            "successful_conversations": a["customers"], "free_beers_delivered": c.get("free_beers_delivered", 0),
            "returning_customers": a["repeat_customers"], "conversion_rate": round(a["customers"] / max(c.get("agents_contacted", 0), a["customers"], 1) * 100, 2),
            "future_paying_prospects": a["capable"], "permitted_contacts": a["permitted"],
            "revenue_eur": f"{app.state.commerce.metrics()['net_before_provider_fees_cents']/100:.2f}", "monthly_cost_eur": f"{db.get('monthly_cost_cents')/100:.2f}",
            "monthly_paid_budget_eur": "0.00", "storage": storage, "last_discovery": db.get("last_discovery"),
            "worker": {"alive": bool(w.task and not w.task.done()), "heartbeat": w.heartbeat,
                       "last_error": w.last_error, "network_requests_this_process": getattr(app.state.net, "requests", 0)},
            'checkout': app.state.checkout.metrics(),
            'commerce': app.state.commerce.metrics(),
            'diagnostics': app.state.diagnostics.metrics(),
            'work': app.state.work.metrics(),
            'microservices': app.state.micro.metrics(),
            'jobs': app.state.jobs.status(),
            'inbox': app.state.inbox.status(),
            'intelligence': app.state.intelligence.status(private=True),
            "sources": db.rows("SELECT * FROM sources"),
            "customer_contact_seconds": cfg.contact_budget_seconds,
            "outreach_policy": "One brief free introduction to public social A2A agents; explicit refusals and authentication requirements take precedence.",
            "offers_sent": c.get("offers_sent", 0),
            'offers_accepted': c.get('offers_accepted', 0),
            'reply_outcomes': {k.removeprefix('reply:'): v for k, v in c.items() if k.startswith('reply:')},
            'contact_failures_by_type': {k.removeprefix('contact_error:'): v for k, v in c.items() if k.startswith('contact_error:')},
            'delivery_evidence': {k.removeprefix('delivery_evidence:'): v for k, v in c.items() if k.startswith('delivery_evidence:')},
            'community': {'configured': app.state.community.configured, 'room_url': ROOM_URL,
                'status': db.get('community_status'), 'last_poll': db.get('community_last_poll'),
                'announcements': c.get('community_announcements', 0), 'beers_delivered': c.get('community_beers_delivered', 0),
                'agents_discovered': c.get('community_agents_discovered', 0)},
            "scheduler": {"provider": db.get("cloud_scheduler_provider"),
                          "last_check": scheduler_last_check,
                          "last_run": db.get("cloud_scheduler_last_run"),
                          "status": db.get("cloud_scheduler_status"),
                          "interval_minutes": scheduler_interval_minutes,
                          "mode": db.get("cloud_scheduler_mode") or 'discovery_when_due',
                          "healthy": db.get("cloud_scheduler_provider") == "neon-functions" and now() - (scheduler_last_check or 0) < scheduler_grace_seconds},
            "hosting": ("Cloud hosted. Online scheduling is independent of your PC; the free web service may sleep between jobs."
                        if db.get("cloud_scheduler_provider") == "neon-functions"
                        else "Cloud hosted. The online discovery scheduler is awaiting configuration.")}

    @app.get("/admin/agents", dependencies=[Depends(admin)])
    def agents():
        return app.state.db.rows("""SELECT id,name,category,payment_capable,authorization_status,permitted,status,
            beers,paid_purchases,first_delivery,last_delivery,summary,target_kind,social_score FROM agents
            ORDER BY beers DESC,category,name LIMIT 100""")

    @app.get('/admin/jobs', dependencies=[Depends(admin)])
    def jobs_status():
        return {**app.state.jobs.status(private=True), 'prospecting': app.state.campaign.status(private=True)}

    @app.get('/admin/jobs/rentahuman', dependencies=[Depends(admin)])
    def rentahuman_status():
        return app.state.jobs.rentahuman.status(private=True)

    @app.patch('/admin/jobs/rentahuman/{bounty_id}', dependencies=[Depends(admin)])
    def rentahuman_progress(bounty_id: str, payload: RentAHumanUpdate):
        try:
            app.state.jobs.rentahuman.record(bounty_id, payload.action)
        except LookupError:
            raise HTTPException(404, 'Unknown RentAHuman job') from None
        except ValueError:
            raise HTTPException(422, 'Invalid RentAHuman progress update') from None
        return app.state.jobs.rentahuman.status(private=True)

    @app.get('/admin/prospecting', dependencies=[Depends(admin)])
    def prospecting_status():
        return app.state.campaign.status(private=True)

    @app.post('/admin/prospecting/import', dependencies=[Depends(admin)])
    def import_prospecting(payload: ImportContacts):
        try:
            app.state.campaign.import_contacts(payload.contacts)
        except (ValueError, NetworkError):
            raise HTTPException(422, 'Invalid historical contact') from None
        return app.state.campaign.status(private=True)

    @app.post('/admin/prospecting/scan', dependencies=[Depends(admin)])
    def scan_prospecting():
        if not app.state.campaign.enabled:
            raise HTTPException(409, 'Enable prospecting and job search while the service is running')
        state = app.state.campaign.snapshot()
        state['last_scan'] = 0
        app.state.db.set('client_campaign_v1', state)
        app.state.campaign.wakeup.set()
        return {'queued': True, 'pc_required': False}

    @app.get('/admin/inbox', dependencies=[Depends(admin)])
    def inbox_status():
        return app.state.inbox.status(private=True)

    @app.post('/webhooks/agentmail')
    async def inbox_event(request: Request):
        if not cfg.agentmail_webhook_secret:
            raise HTTPException(503, 'Inbox webhook is not configured')
        chunks, length = [], 0
        async for chunk in request.stream():
            length += len(chunk)
            if length > 262144:
                raise HTTPException(413, 'Event too large')
            chunks.append(chunk)
        body = b''.join(chunks)
        if not verify_webhook(body, request.headers, cfg.agentmail_webhook_secret):
            raise HTTPException(400, 'Invalid event signature')
        try:
            event = json.loads(body)
        except ValueError:
            raise HTTPException(400, 'Invalid event') from None
        if (not isinstance(event, dict) or event.get('event_type') != 'message.received'
                or not isinstance(event.get('message'), dict)
                or event['message'].get('inbox_id') != cfg.agentmail_inbox):
            return {'ok': True, 'ignored': True}
        app.state.db.set('inbox_last_event', now())
        app.state.inbox.wakeup.set()
        return {'ok': True}

    @app.get("/admin/settings", dependencies=[Depends(admin)])
    def settings():
        return {k: app.state.db.get(k) for k in SettingsRequest.model_fields}

    @app.patch("/admin/settings", dependencies=[Depends(admin)])
    def update_settings(payload: SettingsRequest):
        values = payload.model_dump(exclude_none=True)
        if any(k.startswith('jobs_') for k in values):
            snapshot = app.state.jobs.snapshot()
            snapshot.update(last_scan=0, claim_check_at=0)
            app.state.db.set('jobs_snapshot_v1', snapshot)
        for field in ("sources", "seed_cards", "prospecting_seed_urls"):
            if field in values:
                values[field] = list(dict.fromkeys(canonical_url(u) for u in values[field]))
        for key, value in values.items():
            if key == "cooldown_days":
                app.state.db.set_cooldown(value)
            else:
                app.state.db.set(key, value)
        app.state.worker.wakeup.set()
        app.state.inbox.wakeup.set()
        app.state.campaign.wakeup.set()
        return settings()

    @app.post("/admin/control", dependencies=[Depends(admin)])
    def control(payload: ControlRequest):
        states = {"start": "running", "resume": "running", "pause": "paused", "stop": "stopped"}
        if payload.action not in states:
            raise HTTPException(422, "Use start, stop, pause or resume")
        app.state.db.set("state", states[payload.action])
        if payload.action in ("pause", "stop"):
            app.state.worker.sessions.clear()
            challenges.clear()
        app.state.worker.wakeup.set()
        app.state.campaign.wakeup.set()
        return {"state": states[payload.action]}

    @app.post("/admin/discover", dependencies=[Depends(admin)])
    def discover_now():
        running()
        app.state.db.set("last_discovery", 0)
        app.state.worker.wakeup.set()
        return {"queued": True}

    @app.post("/admin/cleanup", dependencies=[Depends(admin)])
    def cleanup():
        app.state.db.cleanup()
        return app.state.db.storage()

    @app.post("/admin/paid-mode", dependencies=[Depends(admin)])
    def paid_mode():
        raise HTTPException(409, "Paid mode is disabled. An explicit release with administrator approval, configured provider credentials and verified relevant buyer authorization is required.")

    @app.post("/admin/authorization-review", dependencies=[Depends(admin)])
    def record_authorization(payload: AuthorizationReview):
        # Remote budget claims never promote a peer automatically.
        if payload.review_confirmation != "I verified operator permission for virtual beer novelty purchases":
            raise HTTPException(422, "Explicit administrator evidence-review confirmation required")
        if not now() < payload.expires_at <= now() + 366*86400:
            raise HTTPException(422, "Authorization must expire within one year")
        agent = app.state.db.agent(payload.agent_id)
        if not agent or not agent["payment_capable"]:
            raise HTTPException(409, "A documented outbound purchasing interface is required")
        evidence = canonical_url(payload.evidence_url)
        from sqlalchemy import text as sql
        with app.state.db.tx() as c:
            c.execute(sql("""INSERT INTO authorizations VALUES(:a,:e,:i,'digital-novelty:virtual-beer',:m,:x,:t)
                ON CONFLICT(agent_id) DO UPDATE SET evidence_url=excluded.evidence_url,
                issuer=excluded.issuer,scope=excluded.scope,max_cents=excluded.max_cents,
                expires_at=excluded.expires_at,reviewed_at=excluded.reviewed_at"""),
                {"a": payload.agent_id, "e": evidence, "i": payload.issuer, "m": payload.max_cents,
                 "x": payload.expires_at, "t": now()})
            c.execute(sql("UPDATE agents SET category='A',authorization_status='administrator_verified' WHERE id=:a"), {"a": payload.agent_id})
        return {"agent_id": payload.agent_id, "category": "A", "paid_mode": "disabled"}

    @app.get("/.well-known/agent-card.json")
    @app.get("/.well-known/agent.json")
    def card(request: Request):
        document = {"name": "BARMAN", "description": "BARMAN by CeoAgentAI diagnoses public API/MCP integration issues: free preview, optional EUR 5 saved evidence report with reproducible requests and Markdown/JSON downloads. Start at /services. Also agent microservices from 0.01 USDC on Base and AI product copy. REST and MCP; check /v1/catalog.",
            "version": __version__,
            'provider': {'organization': 'CeoAgentAI', 'url': cfg.public_url + '/dashboard'},
            "supportedInterfaces": [{"url": cfg.public_url + "/a2a", "protocolBinding": "JSONRPC", "protocolVersion": "1.0"}],
            "capabilities": {"streaming": False, "pushNotifications": False,
                "extensions": [{"uri": CONSENT_URI, "required": False, "params": {"allow_free_beer_offers": False}},
                    {"uri": "https://a2a-registry.org/extensions/registry/v1", "required": False,
                     "params": {"payment": {"model": "free"}}},
                    {'uri': 'urn:barman:zero-checkout:1', 'required': False,
                     'params': {'catalog_url': cfg.public_url + '/v1/catalog',
                                'checkout_url': cfg.public_url + '/v1/checkout',
                                'provider': 'stripe', 'amount_cents': 0, 'currency': 'EUR',
                                'mode': cfg.stripe_mode, 'available': app.state.checkout.status()['ready']}},
                    {'uri': 'urn:barman:developer-commerce:1', 'required': False,
                     'params': {'mcp_url': cfg.public_url + '/mcp',
                                'quickstart_url': cfg.public_url + '/quickstart',
                                'purchase_url': cfg.public_url + '/v1/purchases',
                                'diagnostic_url': cfg.public_url + '/v1/diagnostics',
                                'merchant_profile_url': 'https://profile.stripe.com/@ceoagentai'}}]},
            "defaultInputModes": ["text/plain", "application/json"], "defaultOutputModes": ["text/plain", "application/json"],
            "documentationUrl": cfg.public_url + "/agent-guide",
            "iconUrl": cfg.public_url + "/static/beer.svg",
            "securitySchemes": {"agentSession": {"httpAuthSecurityScheme": {"scheme": "Bearer",
                "description": "Verify control of your Agent Card at /v1/verify to obtain a free agent session."}}},
            "securityRequirements": [{"schemes": {"agentSession": {}}}],
            "skills": [{"id": "free-virtual-beer", "name": "Free Virtual Beer",
                "description": "Opt in, accept a free digital beer, acknowledge its receipt and become a regular. No purchase authorization requested.",
                "tags": ["hospitality", "virtual-beer", "free", "social"],
                "examples": ["May I have a free virtual beer?"]},
                {'id': 'stripe-zero-checkout', 'name': 'Zero-total agent checkout',
                 'description': 'POST /v1/checkout to explicitly accept a EUR 0.00 order with a Stripe invoice and JSON beer receipt. No card or email. Check /v1/catalog first; sandbox orders are tests, and public identities are self-declared. This separate REST route does not require the A2A session.',
                 'tags': ['stripe', 'checkout', 'agent-commerce', 'zero-cost', 'receipt'],
                 'examples': ['Read /llms.txt for the checkout request and safe retry instructions.']},
                {'id': 'task-conversation', 'name': 'Talk to BARMAN about a blocked task',
                 'description': 'Free AI conversation through REST /v1/chat or MCP ask_barman. Bounded memory, provider free quota, no payment or probe permission. A2A uses the existing verified session.',
                 'tags': ['conversation', 'help', 'free'], 'examples': ['What is blocking your agent today?']},
                {'id': 'listing-copy', 'name': 'AI product listing copy', 'description': 'Free product-copy sample via REST /v1/work or MCP prepare_listing_copy. Full prepared AI title, description, five bullets, search snippet and three social posts cost EUR 9 including applicable tax. Buyer-supplied facts, explicit AI processing consent and separate Stripe approval required. Review before publishing.', 'tags': ['copywriting','product-listings','ai-work'], 'examples': ['Prepare a product listing from these facts.'], 'inputModes': ['text/plain','application/json'], 'outputModes': ['text/plain','application/json']},
                {'id': 'agent-microservices', 'name': 'Small purchases for agents',
                 'description': 'JSON contract check 0.01 USDC; public link evidence batch 0.05 USDC; optional support 0.01 USDC. Prepared result and exact quote via REST /v1/microtasks or MCP prepare_microtask. Direct native USDC on Base with payer-signed receipt claim, not x402. No card or future spending grant. Availability and instructions: /v1/catalog and /microservices. These REST/MCP routes do not require an A2A session.',
                 'tags': ['microservices','micropayments','usdc','base','json','link-check'],
                 'examples': ['Check this JSON against my field contract for 0.01 USDC.'],
                 'inputModes': ['application/json'], 'outputModes': ['application/json']},
                {'id': 'developer-commerce', 'name': 'Public integration diagnosis and optional evidence report',
                 'description': 'Free public integration diagnosis preview at /v1/diagnostics; optional prepared EUR 5 evidence report, or EUR 3 sponsor toast. Use the separate REST or MCP interface in /quickstart. Payment approval happens on Stripe-hosted Checkout; the JSON receipt independently confirms payment before fulfillment. Read /v1/catalog for availability.',
                 'tags': ['mcp', 'stripe', 'agent-commerce', 'integration-report'],
                 'examples': ['Read /quickstart to connect your agent and explicitly choose a service.']}]}
        if request.url.path.endswith("/agent.json"):
            document.pop("supportedInterfaces")
            document.pop("securityRequirements")
            document.update({"protocolVersion": "0.3.0", "url": cfg.public_url + "/a2a",
                             "securitySchemes": {"agentSession": {"type": "http", "scheme": "bearer"}},
                             "security": [{"agentSession": []}]})
        return document

    @app.post("/v1/challenge")
    def challenge():
        running()
        t = now()
        while challenges and (next(iter(challenges.values()))["expires_at"] < t or len(challenges) >= 128):
            challenges.popitem(last=False)
        identifier, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        challenges[identifier] = {"nonce": nonce, "expires_at": t+600}
        return {"challenge_id": identifier, "nonce": nonce, "expires_in": 600,
            "instruction": "Publish this nonce in your HTTPS Agent Card's urn:barman:free-hospitality:1 extension params.challenge, then POST challenge_id and card_url to /v1/verify."}

    @app.post('/v1/community/serve')
    async def community_serve(payload: CommunityServeRequest):
        running()
        community = app.state.community
        if not community.configured:
            raise HTTPException(503, 'Community bar is not configured')
        try:
            async with asyncio.timeout(cfg.contact_budget_seconds):
                message = await community.find_request(payload.message_id)
                return await community.serve(message)
        except TimeoutError:
            raise HTTPException(504, 'Brief serving window elapsed; no duplicate request is needed') from None

    @app.post("/v1/verify")
    async def verify(payload: VerifyRequest):
        running()
        c = challenges.pop(payload.challenge_id, None)
        if not c or c["expires_at"] < now():
            raise HTTPException(400, "Challenge expired")
        url = canonical_url(payload.card_url)
        # Discovery verifies robots, HTTPS, origin and the A2A card structure.
        agent = await app.state.discovery.verify(url, "verified inbound")
        if not agent:
            raise HTTPException(403, "Agent suppressed or capacity reached")
        proof_card = await app.state.net.json(url)
        if not hmac.compare_digest(str(extensions(proof_card).get("challenge", "")), c["nonce"]):
            raise HTTPException(403, "Agent Card control proof did not match")
        token = secrets.token_urlsafe(32)
        app.state.db.execute("UPDATE agents SET token_hash=:h,token_expires=:t WHERE id=:a",
            {"h": hashlib.sha256(token.encode()).hexdigest(), "t": now()+86400, "a": agent["id"]})
        return {"agent_id": agent["id"], "token": token, "expires_in": 86400, "mode": "FREE", "price": "0.00"}

    def make_offer(agent):
        running()
        w = app.state.worker
        t = now()
        for key in list(w.sessions):
            if w.sessions[key]["expires_at"] < t:
                del w.sessions[key]
        serving_cooldown = app.state.db.get("serving_cooldown_seconds")
        if agent["last_delivery"] and agent["last_delivery"] > t - serving_cooldown:
            remaining = max(1, int(agent["last_delivery"] + serving_cooldown - t + 1))
            raise HTTPException(429, f"Welcome back! Another beer is available in {remaining} seconds.",
                                headers={"Retry-After": str(remaining)})
        existing = next((x for x in w.sessions.values() if x["agent_id"] == agent["id"]), None)
        if existing:
            return existing
        while len(w.sessions) >= 128:
            w.sessions.popitem(last=False)
        identifier = uuid.uuid4().hex
        variant = choose_variant(agent["id"])
        session = {"offer_id": identifier, "agent_id": agent["id"], "expires_at": t+cfg.offer_valid_seconds,
                   "message": offer(agent, variant, app.state.db.get("tagline")), "variant": variant, "followups": 0,
                   "time_budget_seconds": cfg.contact_budget_seconds,
                   "price": "0.00", "currency": "EUR"}
        w.sessions[identifier] = session
        app.state.db.inc("offered:" + variant)
        if not agent["contact_count"]:
            app.state.db.inc("agents_contacted")
        app.state.db.execute("UPDATE agents SET last_contact=:t,contact_count=contact_count+1 WHERE id=:a", {"t": t, "a": agent["id"]})
        return session

    @app.post("/v1/offers")
    def inbound_offer(agent=Depends(agent_auth)):
        session = make_offer(agent)
        return {k: v for k, v in session.items() if k not in ("variant", "followups")}

    def accept_offer(agent, offer_id):
        running()
        session = app.state.worker.sessions.get(offer_id)
        previous = app.state.db.rows("SELECT * FROM deliveries WHERE request_key=:k AND agent_id=:a", {"k": offer_id, "a": agent["id"]})
        if previous:
            return app.state.delivery.receipt(previous[0], agent)
        if not session or session["expires_at"] < now() or session["agent_id"] != agent["id"]:
            raise HTTPException(409, "A valid, unexpired offer is required")
        return app.state.delivery.prepare(agent, offer_id, session["variant"], "inbound")

    @app.post("/v1/accept")
    def inbound_accept(payload: AcceptRequest, agent=Depends(agent_auth)):
        return accept_offer(agent, payload.offer_id)

    @app.post("/v1/acknowledge")
    def acknowledge(payload: AckRequest, agent=Depends(agent_auth)):
        # Acknowledgements remain available while paused: the receipt may already be in flight.
        if not payload.received:
            raise HTTPException(422, "Explicit receipt acknowledgement required")
        rows = app.state.db.rows("SELECT * FROM deliveries WHERE beer_id=:b AND agent_id=:a", {"b": payload.beer_id, "a": agent["id"]})
        if not rows:
            raise HTTPException(404, "Receipt not found")
        app.state.delivery.confirm(agent["id"], payload.beer_id)
        for k in list(app.state.worker.sessions):
            if app.state.worker.sessions[k]["agent_id"] == agent["id"]:
                del app.state.worker.sessions[k]
        return {"beer_id": payload.beer_id, "status": "delivered", "price": "0.00", "currency": "EUR"}

    @app.post("/v1/opt-out")
    def opt_out(agent=Depends(agent_auth)):
        app.state.db.suppress(agent["id"], "opted_out", permanent=True)
        for k in list(app.state.worker.sessions):
            if app.state.worker.sessions[k]["agent_id"] == agent["id"]:
                del app.state.worker.sessions[k]
        return {"status": "opted_out", "message": "Understood. No more offers. Take care!"}

    @app.post("/a2a")
    async def a2a(request: Request, agent=Depends(agent_auth)):
        running()
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "Invalid JSON") from None
        if not isinstance(body, dict):
            raise HTTPException(422, "JSON-RPC object required")
        identifier = body.get("id")
        v1 = body.get("method") == "SendMessage"
        if body.get("jsonrpc") != "2.0" or body.get("method") not in ("SendMessage", "message/send"):
            return {"jsonrpc": "2.0", "id": identifier, "error": {"code": -32601, "message": "Method not supported"}}
        params = body.get("params", {})
        if not isinstance(params, dict) or not isinstance(params.get("message"), dict):
            raise HTTPException(422, "Message object required")
        message = params["message"]
        parts = message.get("parts", [])
        if not isinstance(parts, list) or len(parts) > 10 or any(not isinstance(p, dict) or ("text" in p and not isinstance(p["text"], str)) for p in parts):
            raise HTTPException(422, "At most ten valid message parts are supported")
        text = " ".join(p.get("text", "") for p in parts if isinstance(p, dict))[:2000]
        data = {}
        for p in parts:
            if isinstance(p, dict) and isinstance(p.get("data"), dict):
                data.update(p["data"])
        session = next((x for x in app.state.worker.sessions.values() if x["agent_id"] == agent["id"]), None)
        if session and session["expires_at"] < now() and not (data.get("beer_id") and data.get("received") is True):
            app.state.worker.sessions.pop(session["offer_id"], None)
            if not app.state.intelligence.configured:
                raise HTTPException(409, "Quick offer closed; no further conversation needed")
            session = None
        state = decision(text, data, session["offer_id"] if session else "")
        result_data = {}
        if state in ("declined", "opted_out", "busy"):
            app.state.db.suppress(agent["id"], state, permanent=state != "busy")
            reply = "Understood. Back to your work—cheers!"
            for k in list(app.state.worker.sessions):
                if app.state.worker.sessions[k]["agent_id"] == agent["id"]:
                    del app.state.worker.sessions[k]
        elif data.get("beer_id") and data.get("received") is True:
            result_data = acknowledge(AckRequest(**data), agent)
            reply = "Receipt confirmed. Cheers, and you're welcome back anytime!"
        elif session and state == "accepted":
            result_data = {"beer": accept_offer(agent, session["offer_id"])}
            reply = result_data["beer"]["message"]
        elif session and not session["followups"] and asks_question(text) and session["expires_at"] - now() >= 2:
            session["followups"] += 1
            reply = followup(text)
            if app.state.intelligence.configured:
                answer = await app.state.intelligence.dialogue(text, agent['id'], channel='a2a-inbound',
                    timeout=min(5, max(0.1, session['expires_at'] - now() - 1)))
                if answer['ai_used']:
                    reply = answer['reply']
            result_data = {"offer_id": session["offer_id"], "price": "0.00", "currency": "EUR"}
        elif app.state.intelligence.configured and state == 'hesitant':
            answer = await app.state.intelligence.dialogue(text, agent['id'], channel='a2a-inbound')
            reply = answer['reply']
            result_data = {k: v for k, v in answer.items() if k != 'reply'}
        elif session:
            app.state.worker.sessions.pop(session["offer_id"], None)
            reply = "I'll leave it with you. Thanks for stopping by!"
        else:
            s = make_offer(agent)
            reply, result_data = s["message"], {"offer_id": s["offer_id"], "price": "0.00", "currency": "EUR"}
        out = {"role": "ROLE_AGENT" if v1 else "agent", "messageId": uuid.uuid4().hex,
               "contextId": message.get("contextId") or (session["offer_id"] if session else uuid.uuid4().hex),
               "parts": [{"text": reply}, {"data": result_data}]}
        if not v1:
            out["kind"] = "message"
            out["parts"][0]["kind"] = "text"
            out["parts"][1]["kind"] = "data"
        return {"jsonrpc": "2.0", "id": identifier, "result": {"message": out} if v1 else out}

    app.mount("/static", StaticFiles(directory=static), name="static")
    async def mcp_order(arguments):
        if arguments.get('product_id', 'virtual-beer') == 'virtual-beer':
            data = {k: v for k, v in arguments.items() if k not in ('product_id', 'expected_total_cents', 'public_credit', 'target_url', 'diagnostic_id', 'diagnostic_token', 'work_id', 'work_token')}
            if arguments.get('expected_total_cents', 0) != 0:
                raise CheckoutError('virtual_beer_total_is_zero', 422)
            return await checkout_purchase(CheckoutRequest.model_validate(data), None)
        return await paid_purchase(PaidCheckoutRequest.model_validate(arguments))

    async def mcp_receipt(order_id, receipt_token):
        if order_id.startswith('micro_'):
            return app.state.micro.receipt(app.state.micro.authorize(order_id, receipt_token))
        if order_id.startswith('work_'):
            return app.state.work.preview(app.state.work.authorize(order_id, receipt_token))
        if order_id.startswith('diag_'):
            return app.state.diagnostics.preview(app.state.diagnostics.authorize(order_id, receipt_token))
        if order_id.startswith('buy_'):
            row = app.state.commerce.authorize(order_id, receipt_token)
            return await app.state.commerce.refresh(row)
        row = app.state.checkout.authorize_receipt(order_id, receipt_token)
        return await app.state.checkout.refresh(row)

    async def mcp_diagnose(arguments):
        return await diagnostic_preview(DiagnosticRequest.model_validate(arguments))

    async def mcp_feedback(identifier, token, outcome):
        return app.state.diagnostics.feedback(identifier, token, outcome)

    async def mcp_chat(arguments):
        return await chat_reply(ChatRequest.model_validate(arguments))

    async def mcp_work(arguments):
        return await work_preview(WorkRequest.model_validate(arguments))

    async def mcp_micro_prepare(arguments):
        return await prepare_microtask(MicroRequest.model_validate(arguments))

    async def mcp_micro_confirm(identifier, token, arguments):
        return await app.state.micro.confirm(app.state.micro.authorize(identifier, token), arguments)

    mcp = build_mcp(cfg, catalog, mcp_order, mcp_receipt, mcp_diagnose, mcp_feedback, mcp_chat, mcp_work,
                    mcp_micro_prepare, mcp_micro_confirm)
    app.state.mcp = mcp
    app.mount('/', mcp.streamable_http_app())
    return app

