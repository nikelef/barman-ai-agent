"""Fixed-price, buyer-approved Stripe Checkout offers on the original BARMAN.

The legacy cent boundary and the free zero-invoice flow stay independent.
No card credentials, recurring grants or direct charge requests are accepted.
"""
import asyncio
import hashlib
import hmac
import ipaddress
import json
import re
import socket
import uuid
from urllib.parse import urlsplit

from sqlalchemy import text

from .checkout import CheckoutError
from .db import now
from .network import canonical_url, NetworkError
from .sales import safe_name

PRODUCTS = {
    'sponsor-round': {'name': 'Sponsor a virtual round', 'amount_cents': 300,
        'description': 'A personalised digital toast and optional public sponsor credit. No physical alcohol.'},
    'integration-report': {'name': 'Public agent integration report', 'amount_cents': 500,
        'description': 'A read-only report on your public HTTPS Agent Card, protocol metadata and integration gaps. No payment or message is sent to your agent.'},
    'listing-copy-pack': {'name': 'Product listing copy pack', 'amount_cents': 900,
        'description': 'A prepared AI draft: product title, description, five bullets, search snippet and three social posts, based on buyer supplied facts. Review before publishing.'},
}


class PaidCommerce:
    def __init__(self, db, config, provider, net, diagnostics=None, work=None):
        self.db, self.config, self.provider, self.net = db, config, provider, net
        self.diagnostics = diagnostics
        self.work = work

    def catalog(self):
        ready = bool(self.config.stripe_paid_enabled and self.provider.status()['ready'])
        return [{**p, 'id': key, 'currency': 'EUR', 'available': ready and (key != 'listing-copy-pack' or bool(self.work and self.work.intelligence.configured)),
                 'requires_prepared_preview': key == 'listing-copy-pack',
                 'total_is_fixed': True, 'tax_inclusive': True, 'recurring': False,
                 'payment_approval': 'Stripe-hosted checkout',
                 'fulfillment': 'Private JSON receipt after independently confirmed payment'}
                for key, p in PRODUCTS.items()]

    def row(self, identifier):
        rows = self.db.rows('SELECT * FROM paid_orders WHERE id=:id', {'id': identifier})
        if not rows:
            raise CheckoutError('purchase_not_found', 404)
        return rows[0]

    def token(self, identifier):
        return hmac.new(self.config.admin_token.encode(), ('paid-receipt:' + identifier).encode(), hashlib.sha256).hexdigest()

    def authorize(self, identifier, token):
        if not token or not hmac.compare_digest(self.token(identifier), token):
            raise CheckoutError('receipt_access_required', 401)
        return self.row(identifier)

    def receipt(self, row):
        return {'schema': 'urn:barman:paid-receipt:1', 'order_id': row['id'], 'merchant': 'CeoAgentAI',
            'product_id': row['product_id'], 'product_name': PRODUCTS[row['product_id']]['name'],
            'buyer_name': row['buyer_name'], 'identity_evidence': 'self_declared',
            'status': row['state'], 'amount_cents': row['amount_cents'], 'currency': 'EUR',
            'livemode': bool(row['livemode']), 'qa': bool(row['qa']),
            'payment_status': 'refunded' if row['state'] == 'refunded' else 'paid' if row['paid_at'] else 'unpaid',
            'provider_reference': row['session_ref'] or None, 'payment_reference': row['payment_ref'] or None,
            'invoice_reference': row['invoice_ref'] or None, 'stripe_receipt_url': row['receipt_url'] or None,
            'checkout_url': row['checkout_url'] if row['state'] == 'pending' else None,
            'money_received_cents': row['amount_cents'] - row['refunded_cents'] if row['paid_at'] and row['livemode'] else 0,
            'is_revenue': bool(row['livemode'] and not row['qa'] and row['paid_at']),
            'amounts_are_before_provider_fees': True, 'amounts_include_applicable_tax': True, 'refunded_cents': row['refunded_cents'],
            'fulfillment': json.loads(row['fulfillment_json']) if row['fulfillment_json'] else None,
            'refund_requested': bool(row['refund_requested_at']),
            'diagnostic_id': row.get('diagnostic_id') or None,
            'delivery_scope': ('Prepared AI product listing draft' if row['product_id'] == 'listing-copy-pack' else
                'Prepared public integration diagnosis and reproducible requests' if row.get('prepared_report_json') else 'Original product description'),
            'receipt_url': self.config.public_url + '/v1/purchases/' + row['id']}

    async def validate_target(self, value):
        try:
            target = canonical_url(value)
            parsed = urlsplit(target)
            if parsed.query or urlsplit(value).fragment:
                raise NetworkError('report_url_must_not_contain_query_or_credentials')
            addresses = await asyncio.wait_for(asyncio.to_thread(socket.getaddrinfo, parsed.hostname, 443,
                                               type=socket.SOCK_STREAM), timeout=3)
            if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
                raise NetworkError('report_target_must_be_public')
            return target
        except (NetworkError, OSError, ValueError, TimeoutError):
            raise CheckoutError('report_target_must_be_public_https_without_credentials_or_query', 422) from None

    async def create(self, *, product_id, expected_total_cents, buyer_name, buyer_reference,
                     idempotency_key, accept, public_credit=False, target_url='', source='direct', qa=False,
                     diagnostic_id='', diagnostic_token='', work_id='', work_token=''):
        if not self.config.stripe_paid_enabled:
            raise CheckoutError('paid_offers_not_enabled', 503)
        product = PRODUCTS.get(product_id)
        if (not product or type(expected_total_cents) is not int or expected_total_cents != product['amount_cents']
                or accept is not True or type(public_credit) is not bool):
            raise CheckoutError('explicit_acceptance_of_the_fixed_total_required', 422)
        if public_credit and product_id != 'sponsor-round':
            raise CheckoutError('public_credit_only_available_for_sponsorship', 422)
        if not re.fullmatch(r'[A-Za-z0-9_-]{16,100}', idempotency_key):
            raise CheckoutError('invalid_idempotency_key', 422)
        await self.provider.ensure_account()
        name = safe_name(buyer_name)
        buyer_hash = hashlib.sha256(buyer_reference.encode()).hexdigest()
        request_hash = hashlib.sha256((self.config.stripe_mode + ':' + buyer_hash + ':' + idempotency_key).encode()).hexdigest()
        payload = [product_id, expected_total_cents, name, public_credit, target_url, source, qa]
        if diagnostic_id:
            payload.append(diagnostic_id)
        if work_id:
            payload.append(work_id)
        if (diagnostic_id or diagnostic_token) and product_id != 'integration-report':
            raise CheckoutError('diagnostic_only_available_for_integration_report', 422)
        if (work_id or work_token) and product_id != 'listing-copy-pack':
            raise CheckoutError('work_preview_only_available_for_listing_copy', 422)
        payload_hash = hashlib.sha256(json.dumps(payload, separators=(',', ':')).encode()).hexdigest()
        existing = self.db.rows('SELECT * FROM paid_orders WHERE request_hash=:h', {'h': request_hash})
        if existing:
            row = existing[0]
            if row['payload_hash'] != payload_hash:
                raise CheckoutError('idempotency_payload_mismatch')
        else:
            prepared = ''
            if product_id == 'listing-copy-pack':
                if not self.work or not work_id or not work_token or target_url or public_credit:
                    raise CheckoutError('prepared_copy_preview_required', 422)
                prepared = self.work.prepared(work_id, work_token, buyer_reference, qa=qa)
            if product_id == 'integration-report':
                if diagnostic_id and self.diagnostics:
                    prepared, target_url = self.diagnostics.prepared_report(diagnostic_id, diagnostic_token, buyer_reference, target_url)
                elif diagnostic_id or diagnostic_token:
                    raise CheckoutError('diagnostic_access_required', 401)
                else:
                    target_url = await self.validate_target(target_url)
            elif target_url:
                raise CheckoutError('target_url_only_available_for_integration_report', 422)
            identifier = 'buy_' + uuid.uuid4().hex
            with self.db.tx() as c:
                inserted = c.execute(text('''INSERT INTO paid_orders(id,request_hash,payload_hash,buyer_hash,buyer_name,
                    product_id,amount_cents,source,qa,livemode,created_at,public_credit,target_url,diagnostic_id,prepared_report_json)
                    VALUES(:id,:h,:p,:b,:n,:product,:amount,:s,:q,:l,:t,:credit,:target,:diagnostic,:prepared)
                    ON CONFLICT(request_hash) DO NOTHING'''),
                    {'id': identifier, 'h': request_hash, 'p': payload_hash, 'b': buyer_hash, 'n': name,
                     'product': product_id, 'amount': expected_total_cents, 's': source, 'q': int(qa),
                     'l': int(self.config.stripe_mode == 'live'), 't': now(), 'credit': int(public_credit), 'target': target_url,
                     'diagnostic': diagnostic_id, 'prepared': prepared})
                if inserted.rowcount:
                    cap = c.execute(text('''INSERT INTO counters VALUES(:k,1) ON CONFLICT(key)
                        DO UPDATE SET value=counters.value+1 WHERE counters.value<100'''),
                        {'k': 'paid-daily:' + str(int(now()) // 86400 * 86400)})
                    if not cap.rowcount:
                        raise CheckoutError('paid_checkout_daily_capacity_reached', 429)
            row = self.db.rows('SELECT * FROM paid_orders WHERE request_hash=:h', {'h': request_hash})[0]
            if row['payload_hash'] != payload_hash:
                raise CheckoutError('idempotency_payload_mismatch')
        if row['session_ref'] or row['state'] != 'pending':
            return self.receipt(row), self.token(row['id'])
        holder = self.lease(row['id'])
        try:
            row = self.row(row['id'])
            if not row['session_ref']:
                if now() - row['created_at'] > 1700:
                    raise CheckoutError('expired_checkout_intent_create_a_new_order')
                metadata = {'metadata[barman_purchase_id]': row['id'], 'metadata[product_id]': product_id,
                            'metadata[merchant]': 'CeoAgentAI', 'metadata[qa]': 'true' if qa else 'false'}
                data = {'mode': 'payment', 'client_reference_id': row['id'], **metadata,
                    'payment_method_types[0]': 'card', 'customer_creation': 'always',
                    'billing_address_collection': 'required', 'automatic_tax[enabled]': 'true',
                    'tax_id_collection[enabled]': 'true', 'invoice_creation[enabled]': 'true',
                    'line_items[0][quantity]': '1', 'line_items[0][price_data][currency]': 'eur',
                    'line_items[0][price_data][unit_amount]': str(product['amount_cents']),
                    'line_items[0][price_data][tax_behavior]': 'inclusive',
                    'line_items[0][price_data][product_data][name]': product['name'],
                    'line_items[0][price_data][product_data][description]': (product['description'] if product_id == 'listing-copy-pack' else
                        'Prepared public integration diagnosis: saved probe evidence, reproducible HTTP requests and targeted next steps. No server changes or guaranteed repair.' if row['prepared_report_json'] else product['description']),
                    'success_url': self.config.public_url + ('/services#purchase' if row['source'] == 'service-desk' else '/dashboard#purchase'),
                    'cancel_url': self.config.public_url + ('/services#purchase' if row['source'] == 'service-desk' else '/dashboard#checkout'),
                    'expires_at': str(int(row['created_at']) + 1800)}
                for key, value in metadata.items():
                    data['payment_intent_data[' + key.replace('metadata[', 'metadata][')] = value
                session = await self.provider.api('POST', 'checkout/sessions', data, row['id'] + ':hosted-checkout')
                self.validate_session(session, row)
                url = str(session.get('url') or '')
                parsed = urlsplit(url)
                if (parsed.scheme != 'https' or parsed.hostname != 'checkout.stripe.com'
                        or parsed.username or parsed.password or parsed.port not in (None, 443)):
                    raise CheckoutError('invalid_stripe_checkout_url')
                self.db.execute('UPDATE paid_orders SET session_ref=:r,checkout_url=:u WHERE id=:id',
                                {'r': session['id'], 'u': url, 'id': row['id']})
            return self.receipt(self.row(row['id'])), self.token(row['id'])
        finally:
            self.db.execute('DELETE FROM leases WHERE holder=:h', {'h': holder})

    def lease(self, identifier):
        holder = uuid.uuid4().hex
        with self.db.tx() as c:
            reserved = c.execute(text('''INSERT INTO leases VALUES(:k,:h,:until)
                ON CONFLICT(name) DO UPDATE SET holder=excluded.holder,until_at=excluded.until_at
                WHERE leases.until_at<:t'''), {'k': 'purchase:' + identifier, 'h': holder, 'until': now()+30, 't': now()})
            if not reserved.rowcount:
                raise CheckoutError('purchase_in_progress_retry_same_key')
        return holder

    def validate_session(self, session, row):
        if (session.get('object') != 'checkout.session' or not re.fullmatch(r'cs_(?:test|live)_[A-Za-z0-9]+', str(session.get('id', '')))
                or (row['session_ref'] and session.get('id') != row['session_ref'])
                or session.get('mode') != 'payment' or session.get('currency') != 'eur'
                or type(session.get('amount_total')) is not int or session['amount_total'] != row['amount_cents']
                or session.get('client_reference_id') != row['id'] or session.get('livemode') is not bool(row['livemode'])
                or session.get('metadata', {}).get('barman_purchase_id') != row['id']
                or session.get('metadata', {}).get('product_id') != row['product_id']):
            raise CheckoutError('stripe_paid_checkout_mismatch')

    async def refresh(self, row):
        if not row['session_ref']:
            return self.receipt(row)
        await self.provider.ensure_account()
        session = await self.provider.api('GET', 'checkout/sessions/' + row['session_ref'])
        self.validate_session(session, row)
        if session.get('status') == 'expired' and not row['paid_at']:
            self.db.execute("UPDATE paid_orders SET state='expired' WHERE id=:id AND paid_at IS NULL", {'id': row['id']})
        elif session.get('status') == 'complete' and session.get('payment_status') == 'paid':
            reference = session.get('payment_intent')
            if not isinstance(reference, str) or not re.fullmatch(r'pi_[A-Za-z0-9]+', reference):
                raise CheckoutError('invalid_stripe_payment_reference')
            intent = await self.provider.api('GET', 'payment_intents/' + reference + '?expand[]=latest_charge')
            charge = intent.get('latest_charge')
            if (intent.get('id') != reference or intent.get('object') != 'payment_intent'
                    or intent.get('status') != 'succeeded' or intent.get('currency') != 'eur'
                    or intent.get('livemode') is not bool(row['livemode'])
                    or type(intent.get('amount')) is not int or type(intent.get('amount_received')) is not int
                    or intent.get('amount') != row['amount_cents'] or intent.get('amount_received') != row['amount_cents']
                    or intent.get('metadata', {}).get('barman_purchase_id') != row['id']
                    or intent.get('metadata', {}).get('product_id') != row['product_id']
                    or not isinstance(charge, dict) or charge.get('paid') is not True or charge.get('captured') is not True
                    or charge.get('object') != 'charge' or charge.get('livemode') is not bool(row['livemode'])
                    or charge.get('payment_intent') != reference or not re.fullmatch(r'ch_[A-Za-z0-9]+', str(charge.get('id', '')))
                    or type(charge.get('amount')) is not int or charge.get('amount') != row['amount_cents'] or charge.get('currency') != 'eur'):
                raise CheckoutError('stripe_positive_payment_not_confirmed')
            refunded = charge.get('amount_refunded')
            if type(refunded) is not int or not 0 <= refunded <= row['amount_cents']:
                raise CheckoutError('stripe_refund_amount_mismatch')
            lines = await self.provider.api('GET', 'checkout/sessions/' + row['session_ref'] + '/line_items')
            items = lines.get('data', [])
            if (lines.get('has_more') is not False or len(items) != 1 or type(items[0].get('quantity')) is not int or items[0].get('quantity') != 1
                    or type(items[0].get('price', {}).get('unit_amount')) is not int
                    or items[0].get('price', {}).get('unit_amount') != row['amount_cents']
                    or items[0].get('price', {}).get('currency') != 'eur'):
                raise CheckoutError('stripe_paid_line_item_mismatch')
            receipt_url = str(charge.get('receipt_url') or '')
            parsed = urlsplit(receipt_url)
            if receipt_url and (parsed.scheme != 'https' or parsed.hostname != 'pay.stripe.com'
                                or parsed.username or parsed.password or parsed.port not in (None, 443)):
                raise CheckoutError('invalid_stripe_receipt_url')
            self.db.execute('''UPDATE paid_orders SET state=CASE WHEN :refunded=amount_cents OR refunded_cents=amount_cents THEN 'refunded'
                WHEN fulfilled_at IS NULL THEN 'paid' ELSE 'fulfilled' END,paid_at=COALESCE(paid_at,:t),
                payment_ref=:payment,invoice_ref=:invoice,
                refunded_cents=CASE WHEN :refunded>refunded_cents THEN :refunded ELSE refunded_cents END,
                receipt_url=:url WHERE id=:id''',
                {'id': row['id'], 't': now(), 'payment': reference, 'invoice': session.get('invoice') or '',
                 'refunded': refunded, 'url': receipt_url})
            await self.fulfill(self.row(row['id']))
        return self.receipt(self.row(row['id']))

    async def cancel(self, row):
        if not row['session_ref'] or row['state'] != 'pending':
            return self.receipt(row)
        await self.provider.ensure_account()
        session = await self.provider.api('GET', 'checkout/sessions/' + row['session_ref'])
        self.validate_session(session, row)
        if session.get('status') == 'open' and session.get('payment_status') == 'unpaid':
            try:
                await self.provider.api('POST', 'checkout/sessions/' + row['session_ref'] + '/expire',
                                        {}, row['id'] + ':cancel')
            except CheckoutError:
                # A payment may win the race with cancellation; re-read Stripe.
                pass
        return await self.refresh(row)

    async def fulfill(self, row):
        if row['state'] != 'paid' or row['fulfilled_at']:
            return
        holder = self.lease(row['id'])
        try:
            row = self.row(row['id'])
            if row['state'] != 'paid' or row['fulfilled_at']:
                return
            if row['product_id'] == 'sponsor-round':
                result = {'kind': 'virtual-toast', 'message': 'Cheers, ' + row['buyer_name'] +
                          '! Here is to useful work, friendly agents and a round of good company. 🍻',
                          'public_credit': bool(row['public_credit']), 'physical_alcohol': False}
            elif row['product_id'] == 'listing-copy-pack':
                if not row.get('prepared_report_json'):
                    raise CheckoutError('prepared_copy_snapshot_missing', 409)
                result = json.loads(row['prepared_report_json'])
            else:
                result = json.loads(row['prepared_report_json']) if row.get('prepared_report_json') else await self.integration_report(row['target_url'])
            self.db.execute("""UPDATE paid_orders SET state='fulfilled',fulfilled_at=:t,fulfillment_json=:body
                WHERE id=:id AND state='paid' AND fulfilled_at IS NULL""",
                {'id': row['id'], 't': now(), 'body': json.dumps(result, ensure_ascii=False, separators=(',', ':'))})
        finally:
            self.db.execute('DELETE FROM leases WHERE holder=:h', {'h': holder})

    async def integration_report(self, target):
        result = {'kind': 'agent-integration-report', 'schema': 'urn:barman:integration-report:1',
                  'target_url': target, 'checked_at': now(), 'checks': [],
                  'scope': 'Public HTTPS Agent Card and declared interfaces. No messages, charges or private endpoints are tested.',
                  'interpretation': 'Observed metadata and reachability, not a security certification or proof of purchasing authority.'}
        checks = result['checks']
        def record(name, passed, detail):
            checks.append({'check': name, 'passed': passed, 'detail': detail})
        try:
            async with asyncio.timeout(8):
                if not await self.net.robots_allowed(target):
                    raise NetworkError('robots_disallowed_or_unavailable')
                record('robots_permission', True, 'Public read permitted by robots policy.')
                raw = await self.net.request('GET', target)
                card = json.loads(raw)
                if not isinstance(card, dict):
                    raise NetworkError('agent_card_is_not_a_json_object')
                record('public_json_card', True, 'Public HTTPS JSON retrieved using DNS-pinned transport.')
                record('agent_name', bool(isinstance(card.get('name'), str) and card['name'].strip()), 'A nonempty agent name is required.')
                record('agent_description', bool(card.get('description')), 'A description helps callers choose an appropriate task.')
                interfaces = card.get('supportedInterfaces') or ([{'url': card.get('url')}] if card.get('url') else [])
                good = []
                for interface in interfaces[:20] if isinstance(interfaces, list) else []:
                    if not isinstance(interface, dict):
                        continue
                    try:
                        endpoint = canonical_url(interface.get('url'))
                        good.append(urlsplit(endpoint).hostname == urlsplit(target).hostname)
                    except NetworkError:
                        good.append(False)
                record('declared_https_interface', bool(good) and all(good), 'Declared interfaces should be valid same-host HTTPS URLs; transport is not invoked.')
                record('protocol_version', bool(card.get('protocolVersion') or any(isinstance(i, dict) and i.get('protocolVersion') for i in interfaces if isinstance(interfaces, list))), 'Publish an explicit A2A protocol version.')
                skills = card.get('skills')
                record('discoverable_skills', isinstance(skills, list) and bool(skills), 'At least one structured skill should describe its inputs and purpose.')
                record('authentication_declaration', 'securitySchemes' in card or 'security' in card or 'securityRequirements' in card,
                       'State whether authentication is required. An absent declaration does not establish public-call permission.')
                record('documentation', bool(card.get('documentationUrl')), 'Publish an integration guide with request, response and retry examples.')
        except (NetworkError, ValueError, TimeoutError, TypeError):
            record('card_fetch_or_parse', False, 'The public card could not be read within the bounded check. Check HTTPS, robots policy, public DNS, JSON and response size.')
        result['passed_checks'] = sum(c['passed'] for c in checks)
        result['total_checks'] = len(checks)
        result['recommended_fixes'] = [c['detail'] for c in checks if not c['passed']]
        return result

    def refund_request(self, row, reason):
        if not row['paid_at']:
            raise CheckoutError('refund_request_requires_confirmed_payment')
        self.db.execute('''UPDATE paid_orders SET refund_requested_at=COALESCE(refund_requested_at,:t),
            refund_reason=:reason WHERE id=:id''', {'id': row['id'], 't': now(), 'reason': safe_name(reason)[:200]})
        return {'order_id': row['id'], 'refund_requested': True, 'status': 'merchant_review_required'}

    async def process_event(self, event):
        if event.get('type') not in ('checkout.session.completed', 'checkout.session.expired',
                'checkout.session.async_payment_succeeded', 'payment_intent.succeeded', 'charge.refunded', 'invoice.paid'):
            return None
        obj = event.get('data', {}).get('object')
        if not isinstance(obj, dict):
            return None
        reference = obj.get('id', '')
        identifier = obj.get('metadata', {}).get('barman_purchase_id', '')
        rows = self.db.rows('''SELECT * FROM paid_orders WHERE session_ref=:r OR payment_ref=:r OR invoice_ref=:r
            OR (payment_ref=:payment AND :payment<>'') OR (id=:id AND :id<>'')''',
            {'r': reference, 'id': identifier, 'payment': obj.get('payment_intent') if isinstance(obj.get('payment_intent'), str) else ''})
        if not rows:
            return None
        result = await self.refresh(rows[0])
        return {'received': True, 'outcome': result['status']}

    def metrics(self):
        counts = self.db.rows('''SELECT
            COALESCE(SUM(CASE WHEN livemode=1 AND qa=0 AND paid_at IS NOT NULL THEN 1 ELSE 0 END),0) live_paid_orders,
            COALESCE(SUM(CASE WHEN livemode=1 AND qa=0 AND paid_at IS NOT NULL THEN amount_cents ELSE 0 END),0) gross_received_cents,
            COALESCE(SUM(CASE WHEN livemode=1 AND qa=0 AND paid_at IS NOT NULL THEN refunded_cents ELSE 0 END),0) refunded_cents,
            COALESCE(SUM(CASE WHEN qa=1 THEN 1 ELSE 0 END),0) qa_orders,
            COALESCE(SUM(CASE WHEN livemode=0 AND qa=0 THEN 1 ELSE 0 END),0) sandbox_orders,
            COALESCE(SUM(CASE WHEN state='pending' AND qa=0 THEN 1 ELSE 0 END),0) pending_orders,
            COALESCE(SUM(CASE WHEN refund_requested_at IS NOT NULL AND state<>'refunded' THEN 1 ELSE 0 END),0) refund_requests
            FROM paid_orders''')[0]
        return {**counts, 'enabled': self.config.stripe_paid_enabled, 'amounts_include_applicable_tax': True,
                'net_before_provider_fees_cents': counts['gross_received_cents'] - counts['refunded_cents']}

    def sponsors(self):
        return self.db.rows("""SELECT buyer_name,paid_at FROM paid_orders WHERE product_id='sponsor-round'
            AND state='fulfilled' AND livemode=1 AND qa=0 AND public_credit=1 AND refunded_cents=0
            ORDER BY paid_at DESC LIMIT 25""")
