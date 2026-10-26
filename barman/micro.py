"""Opt-in, prepared microservices. Receive USDC; never sign or send funds.

Each receipt claim is bound to its quote and transaction by the payer's EIP-191
signature. Two fixed public RPC providers must agree on the native USDC event
and its canonical block. One transaction can pay for one prepared quote only.
"""
import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import hmac
import json
import re
import uuid
from urllib.parse import urlsplit

from eth_account import Account
from eth_account.messages import encode_defunct
import httpx
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .checkout import CheckoutError
from .db import now
from .network import NetworkError, canonical_url

NETWORK = 'eip155:8453'
USDC = '0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913'
RPC_URLS = ('https://mainnet.base.org', 'https://base-rpc.publicnode.com')
TRANSFER = '0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'
PRODUCTS = {
    'json-check': {'name': 'JSON contract check', 'atomic': 10000, 'usdc': '0.01',
        'scope': 'One JSON document and an optional bounded JSON Schema contract; syntax, duplicate keys, types and field constraints. No AI or external schema lookup.'},
    'link-check': {'name': 'Public link evidence batch', 'atomic': 50000, 'usdc': '0.05',
        'scope': 'One to five public HTTPS URLs: observed HTTP status, media type, byte count and SHA-256. Anonymous GET only; redirects reported, not followed.'},
    'micro-tip': {'name': 'Optional one-cent support', 'atomic': 10000, 'usdc': '0.01',
        'scope': 'A voluntary digital thank-you and verified payment receipt. No extra service or future spending permission.'},
}
SCHEMA_KEYS = {'$schema', 'title', 'description', 'type', 'properties', 'required',
    'additionalProperties', 'items', 'minItems', 'maxItems', 'minLength', 'maxLength',
    'minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum', 'enum', 'const'}
ADDRESS = r'^0x[0-9a-fA-F]{40}$'
HASH = r'^0x[0-9a-fA-F]{64}$'


class MicroRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_id: str = Field(pattern=r'^(json-check|link-check|micro-tip)$')
    payer_address: str = Field(pattern=ADDRESS)
    expected_total_usdc: str = Field(pattern=r'^0\.(01|05)$')
    accept_price: bool = Field(strict=True)
    idempotency_key: str = Field(pattern=r'^[A-Za-z0-9_-]{16,100}$')
    json_text: str = Field(default='', max_length=16000)
    json_schema: dict | bool | None = None
    urls: list[str] = Field(default_factory=list, max_length=5)
    allow_public_probe: bool = Field(default=False, strict=True)


class MicroPayment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    transaction_hash: str = Field(pattern=HASH)
    payer_signature: str = Field(pattern=r'^0x[0-9a-fA-F]{130}$')


def dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def schema_contract(schema):
    """Deliberately bounded subset: no regex, references, combinators or fetches."""
    try:
        if len(dump(schema)) > 16000:
            raise ValueError()
        budget = [0]
        def walk(node, depth=0):
            budget[0] += 1
            if depth > 12 or budget[0] > 200 or not isinstance(node, (dict, bool)):
                raise ValueError()
            if isinstance(node, bool):
                return
            if set(node) - SCHEMA_KEYS:
                raise ValueError()
            if node.get('$schema', 'https://json-schema.org/draft/2020-12/schema') != 'https://json-schema.org/draft/2020-12/schema':
                raise ValueError()
            properties = node.get('properties', {})
            if not isinstance(properties, dict) or len(properties) > 100:
                raise ValueError()
            for child in properties.values():
                walk(child, depth+1)
            for key in ('items', 'additionalProperties'):
                if key in node:
                    walk(node[key], depth+1)
            if 'enum' in node and (not isinstance(node['enum'], list) or len(node['enum']) > 100):
                raise ValueError()
        walk(schema)
        Draft202012Validator.check_schema(schema)
    except (ValueError, TypeError, RecursionError, SchemaError):
        raise CheckoutError('unsupported_or_invalid_bounded_json_schema', 422) from None


def json_report(source, schema):
    if schema is not None:
        schema_contract(schema)
    duplicates = []
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                duplicates.append(key[:100])
            result[key] = value
        return result
    def invalid_constant(_):
        raise ValueError('nonfinite_number')
    report = {'kind': 'json-check', 'syntax_valid': False, 'schema_supplied': schema is not None,
        'source_sha256': hashlib.sha256(source.encode()).hexdigest(), 'duplicate_keys': [], 'issues': []}
    try:
        value = json.loads(source, object_pairs_hook=pairs, parse_constant=invalid_constant)
        # Bounds also cover deeply nested data before a validator sees it.
        def bounded(node, depth=0):
            if depth > 30:
                raise ValueError('document_depth_limit')
            if isinstance(node, (dict, list)):
                for child in node.values() if isinstance(node, dict) else node:
                    bounded(child, depth+1)
            elif isinstance(node, float) and not (-float('inf') < node < float('inf')):
                raise ValueError('nonfinite_number')
        bounded(value)
        report.update(syntax_valid=True, duplicate_keys=duplicates[:20],
            top_level_type=type(value).__name__, canonical_sha256=hashlib.sha256(dump(value).encode()).hexdigest())
        if schema is not None:
            errors = Draft202012Validator(schema).iter_errors(value)
            for index, error in enumerate(errors):
                if index >= 20:
                    report['more_issues'] = True
                    break
                report['issues'].append({'path': list(error.absolute_path), 'rule': error.validator,
                    'detail': 'Value does not satisfy the agreed ' + str(error.validator) + ' constraint.'})
        report['passes_contract'] = not duplicates and not report['issues'] and not report.get('more_issues')
    except json.JSONDecodeError as error:
        report['issues'] = [{'rule': 'syntax', 'line': error.lineno, 'column': error.colno}]
    except (ValueError, RecursionError, OverflowError):
        report['issues'] = [{'rule': 'finite_values_or_depth_limit'}]
    return report


class BaseVerifier:
    def __init__(self, client=None):
        self.client = client or httpx.AsyncClient(timeout=5, trust_env=False, follow_redirects=False)

    async def close(self):
        await self.client.aclose()

    async def rpc(self, url, method, params):
        if url not in RPC_URLS or method not in {'eth_chainId', 'eth_getTransactionReceipt', 'eth_getBlockByNumber'}:
            raise CheckoutError('micro_rpc_method_refused', 503)
        try:
            response = await self.client.post(url, json={'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})
            if response.status_code != 200 or len(response.content) > 250000:
                raise ValueError()
            data = response.json()
            if data.get('jsonrpc') != '2.0' or type(data.get('id')) is not int or data['id'] != 1 or data.get('error') or 'result' not in data:
                raise ValueError()
            return data['result']
        except (ValueError, TypeError, httpx.HTTPError):
            raise CheckoutError('micro_chain_verification_unavailable_retry', 503) from None

    async def observe(self, url, row, transaction):
        try:
            if await self.rpc(url, 'eth_chainId', []) != hex(8453):
                raise CheckoutError('micro_wrong_chain', 409)
            receipt = await self.rpc(url, 'eth_getTransactionReceipt', [transaction])
            if not receipt:
                raise CheckoutError('micro_payment_not_confirmed_retry', 409)
            if receipt.get('transactionHash', '').lower() != transaction or receipt.get('status') != '0x1':
                raise CheckoutError('micro_payment_failed', 422)
            block_number = receipt['blockNumber']
            if not re.fullmatch(r'^0x(?:0|[1-9a-fA-F][0-9a-fA-F]*)$', block_number) or not re.fullmatch(HASH, receipt.get('blockHash', '')):
                raise CheckoutError('micro_chain_response_invalid_retry', 503)
            block = await self.rpc(url, 'eth_getBlockByNumber', [block_number, False])
            # Safe blocks have been published to Ethereum by the sequencer. This
            # can take minutes; it is stronger than a few unsafe L2 confirmations.
            safe = await self.rpc(url, 'eth_getBlockByNumber', ['safe', False])
            if not block or not safe or int(safe['number'], 16) < int(block_number, 16):
                raise CheckoutError('micro_payment_waiting_for_safe_block_retry', 409)
            if block.get('hash') != receipt.get('blockHash') or block.get('number') != block_number:
                raise CheckoutError('micro_noncanonical_receipt_retry', 409)
            timestamp = int(block['timestamp'], 16)
            if timestamp < int(row['created_at']) or timestamp > int(row['expires_at']):
                raise CheckoutError('micro_transfer_outside_quote_window', 422)
            matches = []
            for entry in receipt.get('logs', []):
                topics = entry.get('topics', [])
                if (entry.get('address', '').lower() != USDC.lower() or len(topics) != 3
                        or topics[0].lower() != TRANSFER or entry.get('removed') is True):
                    continue
                if any(not re.fullmatch(r'^0x0{24}[0-9a-fA-F]{40}$', t) for t in topics[1:]):
                    continue
                if ('0x'+topics[1][-40:]).lower() != row['payer'] or ('0x'+topics[2][-40:]).lower() != row['pay_to']:
                    continue
                if not re.fullmatch(HASH, entry.get('data', '')) or int(entry['data'], 16) != row['amount_atomic']:
                    continue
                if (entry.get('transactionHash', '').lower() != transaction or entry.get('blockHash') != block['hash']
                        or entry.get('blockNumber') != block_number):
                    continue
                matches.append({'transaction_hash': transaction, 'block_hash': block['hash'],
                    'block_number': int(block_number, 16), 'block_timestamp': timestamp,
                    'log_index': int(entry['logIndex'], 16), 'amount_atomic': row['amount_atomic'],
                    'payer': row['payer'], 'pay_to': row['pay_to'], 'network': NETWORK, 'asset': USDC})
            if len(matches) != 1:
                raise CheckoutError('micro_exact_native_usdc_transfer_not_found', 422)
            return matches[0]
        except (KeyError, ValueError, TypeError, AttributeError):
            raise CheckoutError('micro_chain_response_invalid_retry', 503) from None

    async def verify(self, row, transaction):
        results = await asyncio.gather(*(self.observe(url, row, transaction) for url in RPC_URLS))
        if results[0] != results[1]:
            raise CheckoutError('micro_rpc_providers_disagree_retry', 503)
        return {**results[0], 'independent_rpc_sources': list(RPC_URLS), 'confirmation': 'Base safe block; not Ethereum-finalized'}


class MicroDesk:
    def __init__(self, db, config, net, verifier=None):
        self.db, self.config, self.net = db, config, net
        self.verifier = verifier or BaseVerifier()
        self.slots = asyncio.Semaphore(2)

    @property
    def configured(self):
        return bool(re.fullmatch(ADDRESS, self.config.micro_pay_to or '') and int(self.config.micro_pay_to, 16))

    def catalog(self):
        return {'available': self.configured and self.db.get('micro_enabled') and self.db.get('state') == 'running',
            'network': NETWORK, 'asset': USDC, 'asset_decimals': 6,
            'payment_rail': 'direct USDC transfer plus EIP-191 receipt claim; EOA wallets only',
            'pay_to': self.config.micro_pay_to if self.configured else None,
            'products': [{'id': key, **value} for key, value in PRODUCTS.items()],
            'guide_url': self.config.public_url+'/microservices', 'prepare_url': self.config.public_url+'/v1/microtasks',
            'supported_schema_keywords': sorted(SCHEMA_KEYS),
            'terms': 'Exact one-time service price; buyer pays any wallet network fee separately. No subscription, automatic debit, token approval, x402 settlement or outgoing merchant payment. Prepare first; pay only within the quote window. A deposit, quote or signature alone is not an earned sale.'}

    def row(self, identifier):
        rows = self.db.rows('SELECT * FROM micro_orders WHERE id=:id', {'id': identifier})
        if not rows:
            raise CheckoutError('micro_quote_not_found', 404)
        return rows[0]

    def token(self, identifier):
        return hmac.new(self.config.admin_token.encode(), ('micro:'+identifier).encode(), hashlib.sha256).hexdigest()

    def authorize(self, identifier, token):
        if not token or not hmac.compare_digest(self.token(identifier), token):
            raise CheckoutError('micro_private_receipt_required', 401)
        return self.row(identifier)

    def claim_text(self, row, transaction):
        return '\n'.join(['BARMAN receipt claim v1', 'Service: '+self.config.public_url,
            'Quote: '+row['id'], 'Report SHA-256: '+row['report_hash'], 'Network: '+NETWORK,
            'Asset: '+USDC, 'Amount atomic: '+str(row['amount_atomic']), 'Pay to: '+row['pay_to'],
            'Payer: '+row['payer'], 'Transaction: '+(transaction.lower() if re.fullmatch(HASH, transaction) else transaction),
            'Receipt claim only. This signature does not authorize a transfer or future spending.'])

    def receipt(self, row):
        paid = row['state'] == 'paid' and bool(row['payment_tx'])
        report = json.loads(row['report_json'])
        preview = ({'issues_shown_in_paid_report': len(report.get('issues', [])),
                    'duplicate_keys_found': len(report.get('duplicate_keys', []))}
                   if row['product_id'] == 'json-check' else
                   {'public_responses_observed': sum('sha256' in x for x in report.get('observations', [])),
                    'urls_requested': len(report.get('observations', []))}
                   if row['product_id'] == 'link-check' else {'optional_support_only': True})
        return {'quote_id': row['id'], 'product_id': row['product_id'], 'state': row['state'], 'qa': bool(row['qa']),
            'payment_confirmed': bool(paid and not row['qa']), 'amount_usdc': str(Decimal(row['amount_atomic'])/1000000),
            'amount_atomic': row['amount_atomic'], 'network': NETWORK, 'asset': USDC, 'pay_to': row['pay_to'],
            'payer_address': row['payer'], 'created_at': row['created_at'], 'pay_before': row['expires_at'],
            'report_sha256': row['report_hash'], 'payment_transaction': row['payment_tx'],
            'preview': preview, 'result': report if paid or row['qa'] else None,
            'proof': json.loads(row['proof_json']) if paid else None,
            'receipt_url': self.config.public_url+'/v1/microtasks/'+row['id'],
            'claim_message_template': self.claim_text(row, 'TRANSACTION_HASH'),
            'next_step': 'Deliverable available; do not pay again.' if paid or row['qa'] else
                'Only if you choose to buy: transfer exact native USDC on Base before pay_before, then submit its transaction hash and personal_sign of claim_message_template with TRANSACTION_HASH replaced by the lower-case hash. Keep the receipt token private. Safe-block confirmation may take several minutes. Retry the same receipt; never send a second payment because confirmation is delayed.'}

    async def prepare(self, payload, qa=False):
        data = MicroRequest.model_validate(payload).model_dump()
        if not self.catalog()['available'] and not qa:
            raise CheckoutError('micro_offers_unavailable', 503)
        if not self.configured:
            raise CheckoutError('micro_receiving_address_unconfigured', 503)
        product = PRODUCTS[data['product_id']]
        payer = data['payer_address'].lower()
        if not int(payer, 16) or (payer == self.config.micro_pay_to.lower() and not qa):
            raise CheckoutError('micro_distinct_payer_required', 422)
        if not data['accept_price'] or data['expected_total_usdc'] != product['usdc']:
            raise CheckoutError('micro_exact_price_acceptance_required', 422)
        if data['product_id'] == 'json-check':
            if not data['json_text'] or data['urls'] or data['allow_public_probe']:
                raise CheckoutError('micro_json_input_required_no_probe', 422)
        elif data['json_text'] or data['json_schema'] is not None:
            raise CheckoutError('micro_unrelated_json_input_refused', 422)
        if data['product_id'] == 'link-check':
            if not data['urls'] or not data['allow_public_probe']:
                raise CheckoutError('micro_explicit_public_probe_permission_required', 422)
            try:
                for url in data['urls']:
                    canonical_url(url)
                    p = urlsplit(url)
                    if p.query or p.fragment:
                        raise NetworkError('credential_free_url_required')
            except (ValueError, NetworkError):
                raise CheckoutError('micro_public_https_urls_without_queries_required', 422) from None
        elif data['urls'] or data['allow_public_probe']:
            raise CheckoutError('micro_unrelated_probe_input_refused', 422)
        raw = dump(data)
        if len(raw) > 35000 or re.search(r'(?i)\b(?:sk-or-v1-|(?:sk|rk)_(?:live|test)_|am_us_|am_eu_|fr_agent_|fr_op_)[A-Za-z0-9_-]+|\bbearer\s+\S+', raw):
            raise CheckoutError('micro_input_too_large_or_contains_credentials', 422)
        request_hash = hashlib.sha256(f"{payer}:{data['idempotency_key']}:{qa}".encode()).hexdigest()
        payload_hash = hashlib.sha256(raw.encode()).hexdigest()
        existing = self.db.rows('SELECT * FROM micro_orders WHERE request_hash=:h', {'h': request_hash})
        if existing:
            row = existing[0]
            if row['payload_hash'] != payload_hash:
                raise CheckoutError('micro_idempotency_payload_mismatch', 409)
            return {**self.receipt(row), 'receipt_token': self.token(row['id'])}
        if self.db.storage()['data_bytes'] >= self.db.storage()['cap_bytes']:
            raise CheckoutError('micro_storage_capacity_reached', 429)
        # Reserve quota before probes. Retries of an already saved quote are free.
        with self.db.tx() as conn:
            for key, limit in [(f'micro-day:{int(now())//86400}', 1000), (f'micro-day:{int(now())//86400}:{payer}', 25)]:
                result = conn.execute(text('''INSERT INTO counters VALUES(:key,1) ON CONFLICT(key)
                    DO UPDATE SET value=counters.value+1 WHERE counters.value<:limit'''), {'key': key, 'limit': limit})
                if not result.rowcount:
                    raise CheckoutError('micro_daily_preparation_capacity_reached', 429)
        async with self.slots:
            if data['product_id'] == 'json-check':
                report = json_report(data['json_text'], data['json_schema'])
            elif data['product_id'] == 'micro-tip':
                report = {'kind': 'micro-tip', 'message': 'Thank you for supporting BARMAN\'s free agent help. No future purchase permission was granted.'}
            else:
                observations = []
                for url in data['urls']:
                    item = {'url': url, 'observed_at_utc': datetime.now(timezone.utc).isoformat()}
                    try:
                        async with asyncio.timeout(8):
                            if not await self.net.robots_allowed(url):
                                raise NetworkError('robots_unavailable_or_disallowed')
                            result = await self.net.inspect(url, headers={'Accept': 'application/json,text/html,text/plain;q=0.8'})
                        item.update(http_status=result['status'], media_type=result['media_type'],
                            bytes=len(result['body']), sha256=hashlib.sha256(result['body']).hexdigest(),
                            redirect_reported=300 <= result['status'] < 400)
                    except (NetworkError, TimeoutError):
                        item['error'] = 'unavailable_blocked_or_too_large; no bypass attempted'
                    observations.append(item)
                report = {'kind': 'link-check', 'observations': observations,
                    'scope': 'Observed public responses only; no redirect following, authenticated access, availability guarantee or security certification.'}
                if not any('sha256' in item for item in observations):
                    raise CheckoutError('micro_no_public_observation_available_no_quote', 422)
        created = now()
        identifier = 'micro_'+uuid.uuid4().hex
        report_json = dump(report)
        with self.db.tx() as conn:
            conn.execute(text('''INSERT INTO micro_orders(id,request_hash,payload_hash,product_id,payer,pay_to,
                amount_atomic,qa,created_at,expires_at,report_json,report_hash)
                VALUES(:id,:request,:payload,:product,:payer,:payto,:amount,:qa,:created,:expires,:report,:hash)
                ON CONFLICT(request_hash) DO NOTHING'''), {'id': identifier, 'request': request_hash, 'payload': payload_hash,
                'product': data['product_id'], 'payer': payer, 'payto': self.config.micro_pay_to.lower(),
                'amount': product['atomic'], 'qa': int(qa), 'created': created, 'expires': created+1800,
                'report': report_json, 'hash': hashlib.sha256(report_json.encode()).hexdigest()})
        row = self.db.rows('SELECT * FROM micro_orders WHERE request_hash=:h', {'h': request_hash})[0]
        if row['payload_hash'] != payload_hash:
            raise CheckoutError('micro_idempotency_payload_mismatch', 409)
        return {**self.receipt(row), 'receipt_token': self.token(row['id'])}

    async def confirm(self, row, payload):
        data = MicroPayment.model_validate(payload).model_dump()
        transaction = data['transaction_hash'].lower()
        if row['qa']:
            raise CheckoutError('micro_qa_never_accepts_live_payments', 422)
        try:
            signer = Account.recover_message(encode_defunct(text=self.claim_text(row, transaction)), signature=data['payer_signature'])
        except Exception:
            raise CheckoutError('micro_payer_receipt_signature_required', 401) from None
        if signer.lower() != row['payer']:
            raise CheckoutError('micro_payer_receipt_signature_required', 401)
        if row['state'] == 'paid':
            if row['payment_tx'] != transaction:
                raise CheckoutError('micro_quote_already_paid_do_not_pay_again', 409)
            return self.receipt(row)
        if self.db.rows('SELECT id FROM micro_orders WHERE payment_tx=:tx AND id<>:id', {'tx': transaction, 'id': row['id']}):
            raise CheckoutError('micro_transaction_already_used', 409)
        if now()-row['created_at'] > 30*86400:
            raise CheckoutError('micro_old_claim_requires_manual_review', 409)
        async with self.slots:
            proof = await self.verifier.verify(row, transaction)
        try:
            with self.db.tx() as conn:
                conn.execute(text('''UPDATE micro_orders SET state='paid',payment_tx=:tx,paid_at=:t,proof_json=:proof
                    WHERE id=:id AND state='prepared' AND payment_tx IS NULL'''),
                    {'tx': transaction, 't': now(), 'proof': dump(proof), 'id': row['id']})
        except IntegrityError:
            raise CheckoutError('micro_transaction_already_used', 409) from None
        updated = self.row(row['id'])
        if updated['payment_tx'] != transaction:
            raise CheckoutError('micro_quote_already_paid_do_not_pay_again', 409)
        return self.receipt(updated)

    def metrics(self):
        result = self.db.rows('''SELECT count(*) quotes,
            COALESCE(sum(CASE WHEN state='paid' AND qa=0 THEN 1 ELSE 0 END),0) paid_orders,
            COALESCE(sum(CASE WHEN state='paid' AND qa=0 THEN amount_atomic ELSE 0 END),0) received_atomic,
            count(DISTINCT CASE WHEN state='paid' AND qa=0 THEN payer ELSE NULL END) distinct_payers,
            COALESCE(sum(CASE WHEN qa=1 THEN 1 ELSE 0 END),0) qa_quotes
            FROM micro_orders''')[0]
        return {**result, 'received_usdc': str(Decimal(result['received_atomic'])/1000000),
            'network': NETWORK, 'available': self.catalog()['available'],
            'evidence': 'Matched native USDC transfer on a Base safe block, agreed by two RPC providers, claimed with the payer\'s quote-bound signature. Quotes, tips requested, QA and unrelated wallet deposits are not sales. USDC is separate from EUR/Stripe and is not a bank payout.'}
