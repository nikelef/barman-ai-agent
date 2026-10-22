"""Explicit zero-total purchases, independently verified against Stripe.

No card, email, mandate, subscription, invoice payment or positive charge API is
used. A zero invoice finalizes as paid at Stripe. Test, QA and self-declared
identities remain distinguishable. This never changes the legacy paid boundary.
"""
import hashlib
import hmac
import json
import re
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from sqlalchemy import text

from .db import now
from .sales import safe_name

PRODUCT = 'Virtual Beer — digital novelty, no physical alcohol'


class CheckoutError(Exception):
    def __init__(self, code, status=409):
        self.code, self.status = code, status
        super().__init__(code)


class StripeZeroCheckout:
    def __init__(self, db, config, client=None):
        self.db, self.config = db, config
        self.client = client or httpx.AsyncClient(
            base_url='https://api.stripe.com', timeout=4, trust_env=False,
            follow_redirects=False, limits=httpx.Limits(max_connections=3))
        self.account_verified_at = 0
        self.last_error = ''
        self.account_snapshot = {}
        self.payout_snapshot = {'status': 'live_account_access_required', 'connected': False, 'verified': False,
                                'bank_name': None, 'last4': None, 'checked_at': None}

    @property
    def active_key(self):
        c = self.config
        return c.stripe_sandbox_secret_key if c.stripe_mode == 'test' and c.stripe_sandbox_secret_key else c.stripe_secret_key

    @property
    def api_account_id(self):
        c = self.config
        return c.stripe_sandbox_account_id if c.stripe_mode == 'test' and c.stripe_sandbox_account_id else c.stripe_account_id

    @property
    def configured(self):
        c = self.config
        return bool(c.stripe_enabled and c.stripe_mode in ('test', 'live')
                    and re.fullmatch(r'acct_[A-Za-z0-9]+', self.api_account_id)
                    and re.fullmatch(r'(?:sk|rk)_' + c.stripe_mode + r'_[A-Za-z0-9_]+', self.active_key))

    def status(self):
        return {'merchant': 'CeoAgentAI', 'provider': 'stripe', 'mode': self.config.stripe_mode,
                'account_id': self.config.stripe_account_id, 'configured': self.configured,
                'api_account_id': self.api_account_id,
                'sandbox_account_id': self.config.stripe_sandbox_account_id or None,
                'account_name': self.account_snapshot.get('name'),
                'live_payments_enabled': bool(self.config.stripe_mode == 'live' and self.account_verified_at
                                              and self.account_snapshot.get('charges_enabled')),
                'live_payouts_enabled': self.account_snapshot.get('payouts_enabled') if self.config.stripe_mode == 'live' else None,
                'ready': bool(self.configured and self.account_verified_at),
                'status': self.last_error or ('ready' if self.account_verified_at else
                         'account_verification_pending' if self.configured else 'matching_stripe_key_required'),
                'amount_cents': 0, 'currency': 'EUR', 'positive_charges_enabled': False,
                'identity_evidence': 'self_declared_unless_agent_session_verified',
                'checkout_url': self.config.public_url + '/dashboard#checkout',
                'api_url': self.config.public_url + '/v1/checkout',
                'requires_card': False, 'requires_email': False,
                'sandbox_is_revenue': False}

    async def api(self, method, path, data=None, key=None):
        headers = {'Stripe-Version': '2024-06-20', 'User-Agent': 'BARMAN-Zero-Checkout/1.0'}
        if key:
            headers['Idempotency-Key'] = 'barman-zero:' + key
        try:
            response = await self.client.request(method, '/v1/' + path, data=data,
                auth=(self.active_key, ''), headers=headers)
            if response.is_error or response.is_redirect or len(response.content) > 1_048_576:
                raise CheckoutError('stripe_request_failed', 503)
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError()
            return result
        except (httpx.HTTPError, ValueError):
            raise CheckoutError('stripe_temporarily_unavailable', 503) from None

    async def ensure_account(self):
        if not self.configured:
            raise CheckoutError('matching_stripe_key_required', 503)
        if now() - self.account_verified_at < 600:
            return
        try:
            account = await self.api('GET', 'account')
        except CheckoutError as exc:
            self.account_verified_at = 0
            self.last_error = exc.code
            raise
        if account.get('id') != self.api_account_id:
            self.account_verified_at = 0
            self.last_error = 'stripe_account_mismatch'
            raise CheckoutError(self.last_error, 503)
        self.account_snapshot = {
            'name': account.get('settings', {}).get('dashboard', {}).get('display_name')
                    or account.get('business_profile', {}).get('name'),
            'charges_enabled': account.get('charges_enabled'), 'payouts_enabled': account.get('payouts_enabled')}
        if self.config.stripe_mode == 'live':
            self.account_verified_at = 0
            await self.inspect_payout_destination()
            if account.get('charges_enabled') is not True:
                self.last_error = 'stripe_live_payments_not_enabled'
                raise CheckoutError(self.last_error, 503)
        self.account_verified_at, self.last_error = now(), ''

    async def inspect_payout_destination(self):
        """Read-only live destination check; never configure a bank or create a payout."""
        self.payout_snapshot = {'status': 'bank_destination_not_accessible', 'connected': False, 'verified': False,
                                'bank_name': None, 'last4': None, 'checked_at': now()}
        try:
            banks = await self.api('GET', 'accounts/' + self.api_account_id + '/external_accounts?object=bank_account&limit=100')
        except CheckoutError:
            return
        items = banks.get('data', [])
        if not isinstance(items, list) or banks.get('has_more'):
            return
        bank = next((b for b in items if b.get('currency') == 'eur' and b.get('default_for_currency') is True), None)
        if not bank:
            self.payout_snapshot['status'] = 'no_default_eur_bank_found'
            return
        revolut = 'REVOLUT' in str(bank.get('bank_name', '')).upper()
        # External payout accounts normally remain `new`; Stripe does not run
        # the customer-bank validation flow on these accounts. Connection does
        # not establish bank ownership verification or receipt of a payout.
        usable = bank.get('status') in ('new', 'verified', 'validated')
        enabled = self.account_snapshot.get('payouts_enabled') is True
        connected = bool(revolut and usable and enabled)
        status = ('revolut_connected' if connected else
                  'revolut_payouts_disabled' if usable else
                  'revolut_bank_requires_attention' if bank.get('status') in
                  ('errored', 'verification_failed', 'tokenized_account_number_deactivated') else
                  'revolut_saved_not_verified') if revolut else 'default_eur_bank_is_not_revolut'
        self.payout_snapshot.update(
            status=status, connected=connected,
            verified=bool(connected and bank.get('status') == 'verified'),
            bank_name=bank.get('bank_name'), last4=bank.get('last4'),
            currency=bank.get('currency'), bank_status=bank.get('status'),
            stripe_payouts_enabled=self.account_snapshot.get('payouts_enabled'))

    def rows(self, identifier):
        return self.db.rows('SELECT * FROM checkout_orders WHERE id=:id', {'id': identifier})

    def receipt_token(self, identifier):
        return hmac.new(self.config.admin_token.encode(), ('checkout-receipt:' + identifier).encode(), hashlib.sha256).hexdigest()

    def authorize_receipt(self, identifier, token):
        if not token or not hmac.compare_digest(self.receipt_token(identifier), token):
            raise CheckoutError('receipt_access_required', 401)
        rows = self.rows(identifier)
        if not rows:
            raise CheckoutError('order_not_found', 404)
        return rows[0]

    def receipt(self, row):
        complete = row['state'] == 'completed'
        return {'schema': 'urn:barman:checkout-receipt:1', 'order_id': row['id'],
                'merchant': 'CeoAgentAI', 'buyer_name': row['buyer_name'],
                'identity_evidence': row['identity_evidence'], 'product_name': 'Virtual Beer',
                'beer_id': row['beer_id'], 'representation': '🍺', 'physical_alcohol': False,
                'status': row['state'], 'price': '0.00', 'amount_cents': 0, 'currency': 'EUR',
                'payment_status': 'no_payment_required' if complete else 'unconfirmed',
                'provider_status': 'paid' if complete else 'unconfirmed', 'provider': 'stripe',
                'provider_reference': row['provider_ref'] or None,
                'provider_evidence': 'stripe_invoice_retrieved' if complete else 'awaiting_provider_confirmation',
                'livemode': bool(row['livemode']), 'qa': bool(row['qa']),
                'is_revenue': False, 'money_received_cents': 0,
                'invoice_url': row['invoice_url'] or None,
                'completed_at': datetime.fromtimestamp(row['completed_at'], timezone.utc).isoformat() if row['completed_at'] else None,
                'message': ('Sandbox checkout confirmed. No money moved. Cheers!' if not row['livemode'] else
                            'Your €0.00 checkout is confirmed. No money moved. Cheers!') if complete else
                           'Checkout is pending. Retry with the same idempotency key.',
                'receipt_url': self.config.public_url + '/v1/orders/' + row['id']}

    def metrics(self):
        rows = self.db.rows("""SELECT livemode,qa,state,count(*) n FROM checkout_orders
            GROUP BY livemode,qa,state""")
        result = {'live_zero_checkouts': 0, 'sandbox_zero_checkouts': 0, 'qa_checkouts': 0,
                  'pending_checkouts': 0, 'money_received_cents': 0}
        for row in rows:
            if row['qa']:
                result['qa_checkouts'] += row['n']
            elif row['state'] == 'completed':
                result['live_zero_checkouts' if row['livemode'] else 'sandbox_zero_checkouts'] += row['n']
            else:
                result['pending_checkouts'] += row['n']
        return {**self.status(), **result, 'payout_destination': self.payout_snapshot.copy()}

    async def purchase(self, *, buyer_name, buyer_reference, idempotency_key, source='direct',
                       identity_evidence='self_declared', qa=False):
        await self.ensure_account()
        name = safe_name(buyer_name)
        buyer_hash = hashlib.sha256(buyer_reference.encode()).hexdigest()
        request_hash = hashlib.sha256((self.config.stripe_mode + ':' + buyer_hash + ':' + idempotency_key).encode()).hexdigest()
        payload_hash = hashlib.sha256(json.dumps([name, source, identity_evidence, qa], separators=(',', ':')).encode()).hexdigest()
        existing = self.db.rows('SELECT * FROM checkout_orders WHERE request_hash=:k', {'k': request_hash})
        if existing:
            row = existing[0]
            if row['payload_hash'] != payload_hash:
                raise CheckoutError('idempotency_payload_mismatch')
            if row['state'] == 'completed':
                return self.receipt(row), self.receipt_token(row['id'])
        else:
            # Durable global admission cap also bounds public Stripe object creation.
            identifier = 'ord_' + uuid.uuid4().hex
            day_start = int(now()) // 86400 * 86400
            with self.db.tx() as c:
                inserted = c.execute(text("""INSERT INTO checkout_orders(id,request_hash,payload_hash,buyer_hash,buyer_name,
                    identity_evidence,source,qa,livemode,created_at,beer_id)
                    VALUES(:id,:k,:p,:b,:n,:e,:s,:q,:l,:t,:beer)
                    ON CONFLICT(request_hash) DO NOTHING"""),
                    {'id': identifier, 'k': request_hash, 'p': payload_hash, 'b': buyer_hash, 'n': name,
                     'e': identity_evidence, 's': source, 'q': int(qa), 'l': int(self.config.stripe_mode == 'live'),
                     't': now(), 'beer': 'beer_' + uuid.uuid4().hex})
                if inserted.rowcount:
                    # Same transaction: cap admission without count-then-insert races.
                    reserved = c.execute(text("""INSERT INTO counters VALUES(:k,1)
                        ON CONFLICT(key) DO UPDATE SET value=counters.value+1 WHERE counters.value<1000"""),
                        {'k': 'checkout-daily:' + str(day_start)})
                    if not reserved.rowcount:
                        raise CheckoutError('checkout_daily_capacity_reached', 429)
            row = self.db.rows('SELECT * FROM checkout_orders WHERE request_hash=:k', {'k': request_hash})[0]
            if row['payload_hash'] != payload_hash:
                raise CheckoutError('idempotency_payload_mismatch')
        holder = uuid.uuid4().hex
        with self.db.tx() as c:
            reserved = c.execute(text("""INSERT INTO leases VALUES(:k,:h,:until)
                ON CONFLICT(name) DO UPDATE SET holder=excluded.holder,until_at=excluded.until_at
                WHERE leases.until_at<:t"""),
                {'k': 'checkout:' + row['id'], 'h': holder, 'until': now()+30, 't': now()})
            if not reserved.rowcount:
                raise CheckoutError('checkout_in_progress_retry_same_key')
        try:
            row = self.rows(row['id'])[0]
            if row['state'] != 'completed':
                await self.finalize(row)
            row = self.rows(row['id'])[0]
            return self.receipt(row), self.receipt_token(row['id'])
        finally:
            self.db.execute('DELETE FROM leases WHERE holder=:h', {'h': holder})

    async def finalize(self, row):
        identifier = row['id']
        # Stripe idempotency records may expire after 24 h. Never recreate an
        # ambiguous old operation under a new provider object.
        if now() - row['created_at'] > 23*3600:
            raise CheckoutError('stale_checkout_requires_review')
        metadata = {'metadata[barman_order_id]': identifier, 'metadata[merchant]': 'CeoAgentAI',
                    'metadata[qa]': 'true' if row['qa'] else 'false'}
        if not row['customer_ref']:
            customer = await self.api('POST', 'customers', {'name': row['buyer_name'], **metadata}, identifier + ':customer')
            reference = customer.get('id', '')
            if not re.fullmatch(r'cus_[A-Za-z0-9]+', reference):
                raise CheckoutError('invalid_stripe_customer')
            self.db.execute('UPDATE checkout_orders SET customer_ref=:r WHERE id=:id', {'r': reference, 'id': identifier})
            row = self.rows(identifier)[0]
        if not row['provider_ref']:
            invoice = await self.api('POST', 'invoices', {'customer': row['customer_ref'], 'currency': 'eur',
                'collection_method': 'charge_automatically', 'auto_advance': 'false',
                'pending_invoice_items_behavior': 'exclude', 'automatic_tax[enabled]': 'false',
                'description': PRODUCT, **metadata}, identifier + ':invoice')
            reference = invoice.get('id', '')
            if not re.fullmatch(r'in_[A-Za-z0-9]+', reference):
                raise CheckoutError('invalid_stripe_invoice')
            self.db.execute('UPDATE checkout_orders SET provider_ref=:r WHERE id=:id', {'r': reference, 'id': identifier})
            row = self.rows(identifier)[0]
        invoice = await self.api('GET', 'invoices/' + row['provider_ref'])
        if invoice.get('status') == 'draft':
            # Explicit invoice binding prevents other pending items being billed.
            await self.api('POST', 'invoiceitems', {'customer': row['customer_ref'], 'invoice': row['provider_ref'],
                'amount': '0', 'currency': 'eur', 'description': PRODUCT, **metadata}, identifier + ':item')
            invoice = await self.api('GET', 'invoices/' + row['provider_ref'])
            self.validate(invoice, row, paid=False)
            await self.api('POST', 'invoices/' + row['provider_ref'] + '/finalize',
                           {'auto_advance': 'false'}, identifier + ':finalize')
        # Completion requires a separate authenticated provider read; neither a
        # request, redirect, client claim nor webhook body establishes settlement.
        invoice = await self.api('GET', 'invoices/' + row['provider_ref'])
        self.complete(row, invoice)

    def validate(self, invoice, row, *, paid=True):
        if (invoice.get('object') != 'invoice' or invoice.get('id') != row['provider_ref']
            or invoice.get('customer') != row['customer_ref']
            or invoice.get('livemode') is not bool(row['livemode'])
            or invoice.get('metadata', {}).get('barman_order_id') != row['id']
            or invoice.get('currency') != 'eur' or invoice.get('collection_method') != 'charge_automatically'):
            raise CheckoutError('stripe_invoice_identity_mismatch')
        for field in ('total', 'subtotal', 'amount_due', 'amount_paid', 'amount_remaining', 'starting_balance'):
            if type(invoice.get(field)) is not int or invoice[field] != 0:
                raise CheckoutError('only_zero_total_invoices_allowed')
        lines = invoice.get('lines', {})
        items = lines.get('data', [])
        if lines.get('has_more') is not False or len(items) != 1:
            raise CheckoutError('stripe_invoice_product_mismatch')
        item = items[0]
        if (type(item.get('amount')) is not int or item['amount'] != 0 or item.get('currency') != 'eur'
            or type(item.get('quantity')) is not int or item['quantity'] != 1 or item.get('description') != PRODUCT):
            raise CheckoutError('stripe_invoice_product_mismatch')
        if paid and (invoice.get('status') != 'paid' or invoice.get('paid') is not True
                     or invoice.get('paid_out_of_band') is not False):
            raise CheckoutError('stripe_payment_not_confirmed')

    def complete(self, row, invoice):
        self.validate(invoice, row)
        url = str(invoice.get('hosted_invoice_url') or '')
        parsed = urlsplit(url)
        if url and (parsed.scheme != 'https' or parsed.hostname not in ('invoice.stripe.com', 'pay.stripe.com')
                    or parsed.username or parsed.password or parsed.port not in (None, 443)):
            raise CheckoutError('invalid_stripe_receipt_url')
        self.db.execute("""UPDATE checkout_orders SET state='completed',completed_at=:t,invoice_url=:url
            WHERE id=:id AND state='pending'""", {'t': now(), 'url': url, 'id': row['id']})

    async def refresh(self, row):
        if row['state'] != 'completed' and row['provider_ref']:
            await self.ensure_account()
            invoice = await self.api('GET', 'invoices/' + row['provider_ref'])
            if invoice.get('status') == 'paid':
                self.complete(row, invoice)
        return self.receipt(self.rows(row['id'])[0])

    async def webhook(self, payload, signature):
        secret = self.config.stripe_webhook_secret
        if not secret:
            raise CheckoutError('stripe_webhook_not_configured', 503)
        if len(signature) > 2048:
            raise CheckoutError('invalid_stripe_signature', 400)
        parts = [p.split('=', 1) for p in signature.split(',')]
        timestamps = [p[1] for p in parts if len(p) == 2 and p[0].strip() == 't']
        signatures = [p[1] for p in parts if len(p) == 2 and p[0].strip() == 'v1']
        if len(timestamps) != 1 or not re.fullmatch(r'[0-9]{1,12}', timestamps[0]) or abs(time.time()-int(timestamps[0])) > 300:
            raise CheckoutError('invalid_stripe_signature', 400)
        expected = hmac.new(secret.encode(), timestamps[0].encode() + b'.' + payload, hashlib.sha256).hexdigest()
        if not any(re.fullmatch(r'[a-f0-9]{64}', s) and hmac.compare_digest(expected, s) for s in signatures):
            raise CheckoutError('invalid_stripe_signature', 400)
        try:
            event = json.loads(payload)
            valid = (isinstance(event, dict) and event.get('object') == 'event'
                     and re.fullmatch(r'evt_[A-Za-z0-9]+', str(event.get('id', ''))))
            if not valid:
                raise ValueError()
        except (ValueError, TypeError):
            raise CheckoutError('invalid_stripe_event', 400) from None
        if event.get('livemode') is not (self.config.stripe_mode == 'live'):
            raise CheckoutError('stripe_mode_mismatch', 400)
        if event.get('type') != 'invoice.paid':
            return {'received': True, 'outcome': 'ignored'}
        event_data = event.get('data')
        obj = event_data.get('object') if isinstance(event_data, dict) else None
        if not isinstance(obj, dict):
            raise CheckoutError('invalid_stripe_event', 400)
        rows = self.db.rows('SELECT * FROM checkout_orders WHERE provider_ref=:r', {'r': obj.get('id', '')})
        if not rows:
            return {'received': True, 'outcome': 'unrelated_invoice'}
        await self.refresh(rows[0])
        self.db.execute('INSERT INTO checkout_events VALUES(:id,:o,:t) ON CONFLICT(id) DO NOTHING',
                        {'id': event['id'], 'o': rows[0]['id'], 't': now()})
        return {'received': True, 'outcome': self.rows(rows[0]['id'])[0]['state']}

    async def close(self):
        await self.client.aclose()
