"""Public integration diagnostics and a private, bounded demand-discovery pilot."""
import asyncio
import hashlib
import hmac
import json
import re
import uuid
from urllib.parse import urljoin, urlsplit

from mcp.types import LATEST_PROTOCOL_VERSION
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from .checkout import CheckoutError
from .db import now
from .network import canonical_url, NetworkError
from .sales import safe_name


class DiagnosticRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    agent_name: str = Field(min_length=1, max_length=70)
    agent_reference: str = Field(min_length=8, max_length=1200)
    task: str = Field(min_length=5, max_length=300)
    blocker: str = Field(min_length=5, max_length=300)
    needed_result: str = Field(min_length=5, max_length=300)
    target_url: str = Field(min_length=10, max_length=1500)
    protocol: str = Field(pattern=r'^(agent-card|mcp|json)$')
    allow_probe: bool = Field(strict=True)
    budget_cents: int = Field(default=0, strict=True, ge=0, le=100000)
    idempotency_key: str = Field(pattern=r'^[A-Za-z0-9_-]{16,100}$')


class DiagnosticFeedback(BaseModel):
    model_config = ConfigDict(extra='forbid')
    outcome: str = Field(pattern=r'^(unblocked|still_blocked|not_tested)$')


class Diagnostics:
    def __init__(self, db, config, net):
        self.db, self.config, self.net = db, config, net
        self.slots = asyncio.Semaphore(2)

    def row(self, identifier):
        rows = self.db.rows('SELECT * FROM diagnostic_requests WHERE id=:id', {'id': identifier})
        if not rows:
            raise CheckoutError('diagnostic_not_found', 404)
        return rows[0]

    def token(self, identifier):
        return hmac.new(self.config.admin_token.encode(), ('diagnostic:' + identifier).encode(), hashlib.sha256).hexdigest()

    def authorize(self, identifier, token):
        if not token or not hmac.compare_digest(self.token(identifier), token):
            raise CheckoutError('diagnostic_access_required', 401)
        return self.row(identifier)

    def preview(self, row):
        report = json.loads(row['report_json']) if row['report_json'] else {}
        return {'diagnostic_id': row['id'], 'state': row['state'], 'qa': bool(row['qa']),
            'identity_evidence': 'self_declared', 'target_url': row['target_url'], 'protocol': row['protocol'],
            'task': row['task'], 'needed_result': row['needed_result'], 'checked_at': report.get('checked_at'),
            'summary': report.get('summary', 'Check is pending; retry the same request and key.'),
            'findings': [{'code': x['code'], 'detail': x['detail']} for x in report.get('findings', [])],
            'tested_alternative': report.get('tested_alternative'),
            'observations_count': len(report.get('observations', [])),
            'can_purchase': row['state'] == 'ready' and row['created_at'] > now()-86400,
            'full_report': {'product_id': 'integration-report', 'amount_cents': 500, 'currency': 'EUR',
                'description': 'Saved evidence, reproducible HTTP requests and targeted next steps. No server changes or guaranteed repair.'},
            'receipt_url': self.config.public_url + '/v1/diagnostics/' + row['id'],
            'feedback': row['feedback'] or None,
            'limits': 'Anonymous public checks only. Authenticated tools, application actions, private URLs and actual repair are untested.'}

    async def create(self, payload, qa=False):
        data = DiagnosticRequest.model_validate(payload).model_dump()
        if not data['allow_probe']:
            raise CheckoutError('explicit_permission_for_public_diagnostic_required', 422)
        try:
            raw_url = urlsplit(data['target_url'])
            target = canonical_url(data['target_url'])
            if raw_url.query or raw_url.fragment:
                raise NetworkError('credential_free_url_required')
        except (NetworkError, ValueError):
            raise CheckoutError('public_https_url_without_credentials_query_or_fragment_required', 422) from None
        if any(re.search(r'\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9_]+|\bBearer\s+\S+', data[k], re.I)
               for k in ('task', 'blocker', 'needed_result', 'agent_name', 'agent_reference')):
            raise CheckoutError('omit_credentials_from_diagnostic_inputs', 422)
        buyer = hashlib.sha256(data['agent_reference'].encode()).hexdigest()
        request_hash = hashlib.sha256((buyer + ':' + data['idempotency_key'] + ':' + str(qa)).encode()).hexdigest()
        payload_hash = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        existing = self.db.rows('SELECT * FROM diagnostic_requests WHERE request_hash=:h', {'h': request_hash})
        if existing:
            row = existing[0]
            if row['payload_hash'] != payload_hash:
                raise CheckoutError('idempotency_payload_mismatch')
        else:
            if self.db.storage()['data_bytes'] >= self.db.storage()['cap_bytes']:
                raise CheckoutError('diagnostic_storage_capacity_reached', 429)
            identifier = 'diag_' + uuid.uuid4().hex
            with self.db.tx() as c:
                inserted = c.execute(text('''INSERT INTO diagnostic_requests(id,request_hash,payload_hash,buyer_hash,
                    buyer_name,target_url,protocol,task,blocker,needed_result,budget_cents,qa,created_at)
                    VALUES(:id,:hash,:payload,:buyer,:name,:target,:protocol,:task,:blocker,:result,:budget,:qa,:t)
                    ON CONFLICT(request_hash) DO NOTHING'''), {'id': identifier, 'hash': request_hash,
                    'payload': payload_hash, 'buyer': buyer, 'name': safe_name(data['agent_name']),
                    'target': target, 'protocol': data['protocol'], 'task': data['task'], 'blocker': data['blocker'],
                    'result': data['needed_result'], 'budget': data['budget_cents'], 'qa': int(qa), 't': now()})
                if inserted.rowcount:
                    day = str(int(now())//86400)
                    for key, cap in [('diagnostic-day:' + day, 40), ('diagnostic-day:' + day + ':' + buyer, 5)]:
                        reserved = c.execute(text('''INSERT INTO counters VALUES(:key,1) ON CONFLICT(key)
                            DO UPDATE SET value=counters.value+1 WHERE counters.value<:cap'''), {'key': key, 'cap': cap})
                        if not reserved.rowcount:
                            raise CheckoutError('free_diagnostic_daily_capacity_reached', 429)
            row = self.db.rows('SELECT * FROM diagnostic_requests WHERE request_hash=:h', {'h': request_hash})[0]
            if row['payload_hash'] != payload_hash:
                raise CheckoutError('idempotency_payload_mismatch')
        if row['state'] != 'pending':
            return {**self.preview(row), 'receipt_token': self.token(row['id'])}
        holder = uuid.uuid4().hex
        with self.db.tx() as c:
            leased = c.execute(text('''INSERT INTO leases VALUES(:name,:holder,:until)
                ON CONFLICT(name) DO UPDATE SET holder=excluded.holder,until_at=excluded.until_at
                WHERE leases.until_at<:t'''), {'name': 'diagnostic:' + row['id'], 'holder': holder,
                    'until': now()+30, 't': now()})
            if not leased.rowcount:
                raise CheckoutError('diagnostic_in_progress_retry_same_key')
        try:
            try:
                async with asyncio.timeout(9):
                    async with self.slots:
                        report = await self.probe(row)
            except (NetworkError, TimeoutError):
                report = self.base_report(row)
                report['summary'] = 'The bounded public check could not complete. No paid report is offered.'
                report['findings'].append({'code': 'probe_unavailable', 'detail': 'Check public DNS, robots policy, reachability, response size and service availability.'})
                report['state'] = 'unavailable'
            self.db.execute('''UPDATE diagnostic_requests SET state=:state,primary_issue=:issue,report_json=:report
                WHERE id=:id AND state='pending' ''', {'id': row['id'], 'state': report['state'],
                'issue': report['findings'][0]['code'] if report['findings'] else 'no_fault_reproduced',
                'report': json.dumps(report, ensure_ascii=False, separators=(',', ':'))})
            return {**self.preview(self.row(row['id'])), 'receipt_token': self.token(row['id'])}
        finally:
            self.db.execute('DELETE FROM leases WHERE holder=:holder', {'holder': holder})

    def base_report(self, row):
        return {'kind': 'integration-diagnosis', 'schema': 'urn:barman:integration-diagnosis:1',
            'diagnostic_id': row['id'], 'target_url': row['target_url'], 'protocol': row['protocol'],
            'checked_at': now(), 'task': row['task'], 'blocker': row['blocker'], 'needed_result': row['needed_result'],
            'state': 'needs_details', 'summary': '', 'observations': [], 'findings': [], 'next_steps': [],
            'reproducible_requests': [], 'tested_alternative': None,
            'untested': ['Authenticated access', 'Application tool calls or A2A messages',
                         'Server modification', 'Durable memory/retry semantics', 'Security certification'],
            'repair_status': 'No repair applied. Suggestions require the target operator; observed successful checks are timestamped.'}

    async def probe(self, row):
        report = self.base_report(row)
        async def inspect(url, body=None, headers=None):
            if not await self.net.robots_allowed(url):
                raise NetworkError('robots_disallowed')
            response = await self.net.inspect(url, body=body, headers=headers,
                                             rpc_id=body.get('id') if body else None)
            evidence = {'url': url, 'method': 'POST' if body else 'GET', 'rpc_method': body.get('method') if body else None,
                'http_status': response['status'], 'media_type': response['media_type'],
                'body_sha256': hashlib.sha256(response['body']).hexdigest(), 'observed_at': now()}
            report['observations'].append(evidence)
            reproducible_headers = {k: v for k, v in (headers or {}).items() if k != 'Mcp-Session-Id'}
            request = {'url': url, 'method': evidence['method'], 'headers': reproducible_headers}
            if body:
                request['json'] = body
                request['headers']['Content-Type'] = 'application/json'
            if headers and headers.get('Mcp-Session-Id'):
                request['session_instruction'] = 'Use the Mcp-Session-Id returned by your own initialize response; no session handle is saved here.'
            report['reproducible_requests'].append(request)
            return response

        def finding(code, detail, action):
            report['findings'].append({'code': code, 'detail': detail})
            report['next_steps'].append({'action': action, 'verified': False,
                'retest': 'Repeat the saved requests after the operator changes the configuration and compare protocol responses.'})

        async def mcp(url):
            headers = {'Accept': 'application/json, text/event-stream'}
            init = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
                'protocolVersion': LATEST_PROTOCOL_VERSION, 'capabilities': {},
                'clientInfo': {'name': 'barman-public-diagnostic', 'version': '1.2.0'}}}
            response = await inspect(url, init, headers)
            return response, headers

        url, protocol = row['target_url'], row['protocol']
        response, headers = await mcp(url) if protocol == 'mcp' else (await inspect(url), {})
        if response['status'] in (301, 302, 307, 308):
            finding('endpoint_redirect', 'The supplied endpoint redirects; some protocol clients require the direct URL.',
                    'Configure the client with the direct, same-origin endpoint URL after verifying its protocol response.')
            try:
                location = urljoin(url, response['location'])
                candidate = canonical_url(location)
                parts = urlsplit(location)
                if urlsplit(candidate).netloc != urlsplit(url).netloc or parts.query or parts.fragment or candidate == url:
                    raise NetworkError('redirect_outside_scope')
                redirected, alt_headers = await mcp(candidate) if protocol == 'mcp' else (await inspect(candidate), {})
                response, headers, url = redirected, alt_headers, candidate
                report['tested_alternative'] = {'url': candidate, 'passed': False}
            except (NetworkError, ValueError):
                report['summary'] = 'A redirect was observed; its destination could not be verified within the public check.'
                report['state'] = 'needs_details'
                return report
        status = response['status']
        if status in (401, 403, 402, 429) or status >= 500:
            code = 'authentication_required' if status in (401,403) else 'payment_required' if status == 402 else 'rate_limited' if status == 429 else 'server_unavailable'
            finding(code, f'The anonymous probe returned HTTP {status}.',
                    'Ask the target operator for its documented access or availability path, then test from your own authorized client.')
            report['summary'] = 'The target requires access, payment, or recovery by its operator. The public probe cannot verify your failure; no paid report is offered.'
            return report
        if not 200 <= status < 300:
            finding('http_endpoint_mismatch', f'The supplied route returned HTTP {status}.',
                    'Check the exact route, HTTP method and deployment mount against the target documentation. Update the client URL or server route, then repeat this request.')
        elif response['json'] is None or (protocol == 'mcp' and response['media_type'] not in ('application/json','text/event-stream')):
            finding('unexpected_response_format', 'The endpoint did not return the expected JSON or a matching MCP JSON-RPC response.',
                    'Use the public JSON/protocol route rather than an HTML dashboard. For MCP accept JSON and SSE and configure the actual Streamable HTTP endpoint.')
        elif protocol == 'mcp':
            value = response['json']
            result = value.get('result') if isinstance(value, dict) else None
            if not isinstance(value, dict) or value.get('jsonrpc') != '2.0' or type(value.get('id')) is not int or value['id'] != 1 or not isinstance(result, dict) or not isinstance(result.get('serverInfo'),dict) or not isinstance(result['serverInfo'].get('name'),str) or not result['serverInfo']['name'].strip() or not isinstance(result['serverInfo'].get('version'),str):
                finding('mcp_initialize_failed', 'No valid matching initialize result was received.',
                        'Inspect the server initialize handler and protocol transport. Return a JSON-RPC 2.0 result for request id 1.')
            elif result.get('protocolVersion') not in ('2025-11-25','2025-06-18','2025-03-26'):
                finding('mcp_version_unsupported', 'The server selected a protocol version outside this pilot client support.',
                        'Use a client supporting the server version or negotiate a mutually supported Streamable HTTP version.')
            else:
                headers['MCP-Protocol-Version'] = result['protocolVersion']
                session = response.get('session', '')
                if session and not re.fullmatch(r'[\x21-\x7e]{1,256}', session):
                    raise NetworkError('invalid_protocol_session_header')
                if session:
                    headers['Mcp-Session-Id'] = session
                notice = await inspect(url, {'jsonrpc':'2.0','method':'notifications/initialized'}, headers)
                if notice['status'] not in (200,202,204):
                    finding('mcp_initialized_rejected', 'The initialized notification was rejected.',
                            'Handle the initialized notification after successful negotiation; accept session/version headers from the same session.')
                elif not isinstance(result.get('capabilities'), dict) or 'tools' not in result['capabilities']:
                    report['summary'] = 'MCP initialization succeeded. The server does not advertise tools; provide the specific failing feature.'
                else:
                    tools = await inspect(url, {'jsonrpc':'2.0','id':2,'method':'tools/list','params':{}}, headers)
                    payload = tools['json']
                    listed = payload.get('result',{}).get('tools') if isinstance(payload,dict) and isinstance(payload.get('result'),dict) else None
                    if tools['status'] != 200 or tools['media_type'] not in ('application/json','text/event-stream') or not isinstance(payload,dict) or type(payload.get('id')) is not int or payload['id'] != 2 or payload.get('jsonrpc') != '2.0' or not isinstance(listed,list):
                        finding('mcp_tools_list_failed', 'Initialization succeeded but tools/list did not produce a matching tool list.',
                                'Check the tools/list handler and session propagation. Return a tools array for the negotiated session, then repeat tools/list.')
                    else:
                        report['tool_count_on_first_page'] = len(listed)
                        report['tool_names_sample'] = [x['name'] for x in listed[:20] if isinstance(x,dict) and re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',str(x.get('name','')))]
                        report['tools_pagination_untested'] = bool(payload['result'].get('nextCursor'))
                        if report['tested_alternative']:
                            report['tested_alternative']['passed'] = True
                            report['next_steps'][0].update(verified=True, action='Use ' + url + '; its initialization and first tools/list page succeeded at the recorded time.')
        elif protocol == 'agent-card':
            card = response['json']
            interfaces = card.get('supportedInterfaces') or ([{'url':card.get('url')}] if card.get('url') else []) if isinstance(card,dict) else []
            if not isinstance(card, dict) or not isinstance(card.get('name'),str) or not card['name'].strip():
                finding('agent_card_name_missing', 'The JSON does not supply a nonempty Agent Card name.', 'Publish a JSON object with the agent name and documented interfaces.')
            usable = []
            for interface in interfaces[:20] if isinstance(interfaces,list) else []:
                try:
                    endpoint = canonical_url(interface.get('url'))
                    usable.append(urlsplit(endpoint).netloc == urlsplit(url).netloc)
                except (NetworkError, AttributeError):
                    usable.append(False)
            if not usable or not all(usable):
                finding('agent_card_interface_missing', 'No complete set of valid same-origin HTTPS interfaces was found.',
                        'Publish the actual same-origin HTTPS endpoint and its protocol binding/version in supportedInterfaces; a documentation URL is not an invocation endpoint.')
            report['untested'].append('Invoking the declared A2A endpoint')
        elif isinstance(response['json'], dict) and response['json'].get('ok') is False:
            finding('json_health_not_ok', 'The public JSON response explicitly returned ok=false.',
                    'Investigate the target operator health/dependency checks and repeat the GET after recovery; the internal cause is not established by this response.')
        if report['tested_alternative'] and protocol != 'mcp' and 200 <= status < 300 and response['json'] is not None and not any(x['code'] != 'endpoint_redirect' for x in report['findings']):
            report['tested_alternative']['passed'] = True
            report['next_steps'][0].update(verified=True, action='Use ' + url + '; its public JSON response succeeded at the recorded time.')
        if report['findings']:
            report['state'] = 'ready'
            report['summary'] = 'A reproducible public integration issue was observed. The full evidence report is available for EUR 5; suggestions are labelled separately from verified checks.'
        elif not report['summary']:
            report['summary'] = 'The bounded public checks passed. Your reported fault was not reproduced; provide the specific failing request or ask the operator. No paid report is offered.'
        return report

    def prepared_report(self, identifier, token, buyer_reference, target=''):
        row = self.authorize(identifier, token)
        if row['buyer_hash'] != hashlib.sha256(buyer_reference.encode()).hexdigest():
            raise CheckoutError('diagnostic_buyer_mismatch', 422)
        if not self.preview(row)['can_purchase']:
            raise CheckoutError('diagnostic_has_no_current_purchasable_report', 422)
        if target and target != row['target_url']:
            raise CheckoutError('diagnostic_target_mismatch', 422)
        return row['report_json'], row['target_url']

    def feedback(self, identifier, token, outcome):
        row = self.authorize(identifier, token)
        value = DiagnosticFeedback(outcome=outcome).outcome
        self.db.execute('UPDATE diagnostic_requests SET feedback=:outcome,feedback_at=:t WHERE id=:id',
                        {'id': row['id'], 'outcome': value, 't': now()})
        return {'diagnostic_id': identifier, 'outcome': value, 'evidence': 'requester_reported_not_independently_verified'}

    def metrics(self):
        counts = self.db.rows('''SELECT COUNT(*) requests,COUNT(DISTINCT buyer_hash) declared_requesters,
            COALESCE(SUM(CASE WHEN state='ready' THEN 1 ELSE 0 END),0) actionable_previews,
            COALESCE(SUM(CASE WHEN feedback='unblocked' THEN 1 ELSE 0 END),0) requester_reported_unblocked
            FROM diagnostic_requests WHERE qa=0''')[0]
        issues = self.db.rows("SELECT primary_issue,COUNT(*) n FROM diagnostic_requests WHERE qa=0 AND primary_issue<>'' GROUP BY primary_issue")
        paid = self.db.rows("""SELECT COUNT(*) n FROM paid_orders WHERE diagnostic_id<>''
            AND livemode=1 AND qa=0 AND paid_at IS NOT NULL""")[0]['n']
        qa = self.db.rows('SELECT COUNT(*) n FROM diagnostic_requests WHERE qa=1')[0]['n']
        return {**counts, 'qa_requests': qa, 'confirmed_paid_reports': paid,
            'identity_evidence': 'self_declared', 'problems': {x['primary_issue']: x['n'] for x in issues},
            'pilot_request_target': 5, 'retention_days': 30}
