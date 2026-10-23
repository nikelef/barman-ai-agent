"""No real server action, payment or customer is created by these fixtures."""
import asyncio
import json
import socket

import httpx
import pytest
from fastapi.testclient import TestClient

from barman.app import create_app
from barman.checkout import CheckoutError
from barman.commerce import PaidCommerce
from barman.diagnostics import Diagnostics
from barman.network import SafeHTTP, NetworkError
from barman.db import now
from test_behavior import FakeHTTP
from test_commerce import services
from test_mcp import rpc


def body(**changes):
    return dict(agent_name='Fixture diagnostic',agent_reference='urn:fixture:diagnostic',
        task='Connect my MCP client',blocker='The tool list fails',needed_result='A reproducible next step',
        target_url='https://fixture.example/mcp',protocol='mcp',allow_probe=True,budget_cents=0,
        idempotency_key='fixture-diagnostic-order-0001',**changes)


class ProbeHTTP(FakeHTTP):
    def __init__(self, mode='broken'):
        super().__init__()
        self.mode, self.probes = mode, []
    async def robots_allowed(self,url):
        return self.mode != 'robots'
    async def inspect(self,url,body=None,headers=None,rpc_id=None):
        self.probes.append((url,body,dict(headers or {})))
        method = body.get('method') if body else None
        assert method in (None,'initialize','notifications/initialized','tools/list')
        response = {'status':200,'media_type':'application/json','json':None,'body':b'','location':'','session':''}
        if self.mode.startswith('status:'):
            response['status'] = int(self.mode.split(':')[1])
        elif self.mode == 'redirect' and url.endswith('/mcp/'):
            response.update(status=307,location='/mcp')
        elif self.mode == 'cross-redirect':
            response.update(status=307,location='https://127.0.0.1/mcp')
        elif method == 'initialize':
            response['json'] = {'jsonrpc':'2.0','id':1,'result':{'protocolVersion':'2025-11-25',
                'serverInfo':{'name':'fixture','version':'1'},'capabilities':{'tools':{}}}}
            response['session'] = 'fixture-private-protocol-session'
        elif method == 'notifications/initialized':
            assert headers['MCP-Protocol-Version']=='2025-11-25'
            assert headers['Mcp-Session-Id']=='fixture-private-protocol-session'
            response['status'] = 202
        elif method == 'tools/list':
            assert headers['Mcp-Session-Id']=='fixture-private-protocol-session'
            if self.mode == 'broken':
                response['json'] = {'jsonrpc':'2.0','id':2,'error':{'code':-32601,'message':'fixture'}}
            else:
                response['json'] = {'jsonrpc':'2.0','id':2,'result':{'tools':[{'name':'fixture_read'}]}}
        elif self.mode == 'card':
            response['json'] = {'description':'No name or interface'}
        else:
            response['json'] = {'ok':True}
        response['body'] = json.dumps(response['json']).encode()
        return response


def test_free_preview_is_idempotent_private_and_has_no_payment(db,config):
    async def run():
        net = ProbeHTTP(); service = Diagnostics(db,config,net)
        first = await service.create(body())
        assert first['can_purchase'] and first['state']=='ready'
        assert 'reproducible_requests' not in first and 'observations' not in first
        assert not db.rows('SELECT * FROM paid_orders')
        assert await service.create(body()) == first and len(net.probes)==3
        with pytest.raises(CheckoutError,match='idempotency_payload_mismatch'):
            changed=body();changed['blocker']='Different problem';await service.create(changed)
        with pytest.raises(CheckoutError,match='access_required'):
            service.authorize(first['diagnostic_id'],'0'*64)
        stored=service.row(first['diagnostic_id'])
        assert 'fixture-private-protocol-session' not in stored['report_json']
        assert service.metrics()['requests']==1
    asyncio.run(run())


@pytest.mark.parametrize('status',[401,402,403,429,503])
def test_access_or_unavailable_endpoint_is_not_a_paid_report(db,config,status):
    async def run():
        service=Diagnostics(db,config,ProbeHTTP('status:'+str(status)))
        preview=await service.create(body())
        assert preview['state']=='needs_details' and not preview['can_purchase']
        with pytest.raises(CheckoutError,match='no_current_purchasable'):
            service.prepared_report(preview['diagnostic_id'],preview['receipt_token'],body()['agent_reference'])
    asyncio.run(run())


def test_healthy_preview_and_feedback_never_imply_a_verified_repair(db,config):
    async def run():
        service=Diagnostics(db,config,ProbeHTTP('healthy'))
        preview=await service.create(body())
        assert not preview['can_purchase'] and preview['state']=='needs_details'
        feedback=service.feedback(preview['diagnostic_id'],preview['receipt_token'],'unblocked')
        assert feedback['evidence']=='requester_reported_not_independently_verified'
        assert service.metrics()['requester_reported_unblocked']==1
        qa=body();qa['idempotency_key']='fixture-qa-diagnostic-00002'
        await service.create(qa,qa=True)
        assert service.metrics()['requests']==1 and service.metrics()['qa_requests']==1
    asyncio.run(run())


def test_same_origin_redirect_yields_a_verified_next_step_but_not_a_repair(db,config):
    async def run():
        net=ProbeHTTP('redirect');service=Diagnostics(db,config,net)
        request=body();request['target_url']+='/'
        preview=await service.create(request)
        assert preview['tested_alternative']=={'url':'https://fixture.example/mcp','passed':True}
        report=json.loads(service.row(preview['diagnostic_id'])['report_json'])
        assert report['next_steps'][0]['verified'] is True
        assert report['repair_status'].startswith('No repair applied')
        assert len(net.probes)==4
    asyncio.run(run())


def test_redirect_to_unhealthy_json_is_not_labelled_a_successful_alternative(db,config):
    async def run():
        net=ProbeHTTP('redirect');original=net.inspect
        async def unhealthy(*args,**kwargs):
            result=await original(*args,**kwargs)
            if result['status']==200:
                result['json']={'ok':False};result['body']=b'{"ok":false}'
            return result
        net.inspect=unhealthy
        service=Diagnostics(db,config,net);request=body();request.update(protocol='json',target_url='https://fixture.example/mcp/')
        preview=await service.create(request)
        assert preview['tested_alternative']['passed'] is False
        stored=json.loads(service.row(preview['diagnostic_id'])['report_json'])
        assert all(not step['verified'] for step in stored['next_steps'])
    asyncio.run(run())


@pytest.mark.parametrize('mode',['robots','cross-redirect'])
def test_disallowed_probe_or_out_of_scope_redirect_cannot_be_sold(db,config,mode):
    async def run():
        net=ProbeHTTP(mode);service=Diagnostics(db,config,net)
        preview=await service.create(body())
        assert not preview['can_purchase']
        assert len(net.probes)<=1
    asyncio.run(run())


@pytest.mark.parametrize('target',['http://fixture.example/card','https://name:password@fixture.example/card',
    'https://fixture.example/card?token=secret','https://fixture.example/card#fragment'])
def test_credential_or_non_https_input_is_rejected_before_a_probe(db,config,target):
    async def run():
        net=ProbeHTTP();service=Diagnostics(db,config,net);request=body();request['target_url']=target
        with pytest.raises(CheckoutError,match='public_https'):
            await service.create(request)
        assert not net.probes
    asyncio.run(run())


def test_permission_and_budget_do_not_authorize_a_charge(db,config):
    async def run():
        service=Diagnostics(db,config,ProbeHTTP());request=body();request.update(allow_probe=False,budget_cents=500)
        with pytest.raises(CheckoutError,match='permission'):
            await service.create(request)
        assert not db.rows('SELECT * FROM paid_orders')
    asyncio.run(run())


def test_free_cap_is_atomic_and_retries_do_not_consume_another_slot(db,config):
    async def run():
        service=Diagnostics(db,config,ProbeHTTP('healthy'))
        request=body();first=await service.create(request)
        assert await service.create(request)==first
        for i in range(4):
            changed=body();changed['idempotency_key']=f'fixture-next-diagnostic-{i:04}';await service.create(changed)
        request=body();request['idempotency_key']='fixture-over-capacity-0001'
        with pytest.raises(CheckoutError,match='daily_capacity'):
            await service.create(request)
        assert len(db.rows('SELECT * FROM diagnostic_requests'))==5
    asyncio.run(run())


def test_paid_diagnosis_uses_prepared_snapshot_even_after_preview_is_deleted(db,config):
    async def run():
        commerce,stripe,provider=services(db,config,live=True)
        diag=Diagnostics(db,config,ProbeHTTP());commerce.diagnostics=diag
        preview=await diag.create(body())
        kwargs=dict(product_id='integration-report',expected_total_cents=500,buyer_name='Fixture buyer',
            buyer_reference=body()['agent_reference'],idempotency_key='fixture-diagnostic-paid-0001',accept=True,
            diagnostic_id=preview['diagnostic_id'],diagnostic_token=preview['receipt_token'])
        receipt,token=await commerce.create(**kwargs)
        assert receipt['status']=='pending' and commerce.metrics()['gross_received_cents']==0
        snapshot=commerce.row(receipt['order_id'])['prepared_report_json']
        db.execute('DELETE FROM diagnostic_requests WHERE id=:id',{'id':preview['diagnostic_id']})
        provider.settle(receipt['provider_reference'])
        paid=await commerce.refresh(commerce.authorize(receipt['order_id'],token))
        assert paid['fulfillment']==json.loads(snapshot) and paid['status']=='fulfilled'
        assert paid['money_received_cents']==500 and diag.metrics()['confirmed_paid_reports']==1
        await stripe.close()
    asyncio.run(run())


def test_bad_buyer_expired_quote_and_healthy_preview_fail_before_checkout(db,config):
    async def run():
        commerce,stripe,provider=services(db,config);diag=Diagnostics(db,config,ProbeHTTP());commerce.diagnostics=diag
        preview=await diag.create(body())
        kwargs=dict(product_id='integration-report',expected_total_cents=500,buyer_name='Fixture buyer',
            buyer_reference='urn:fixture:wrong-buyer',idempotency_key='fixture-bad-diagnostic-0001',accept=True,
            diagnostic_id=preview['diagnostic_id'],diagnostic_token=preview['receipt_token'])
        with pytest.raises(CheckoutError,match='buyer_mismatch'):
            await commerce.create(**kwargs)
        kwargs['buyer_reference']=body()['agent_reference']
        db.execute('UPDATE diagnostic_requests SET created_at=:t WHERE id=:id',{'id':preview['diagnostic_id'],'t':now()-86401})
        with pytest.raises(CheckoutError,match='no_current_purchasable'):
            await commerce.create(**kwargs)
        assert not provider.sessions
        await stripe.close()
    asyncio.run(run())


def test_api_and_actual_mcp_free_diagnosis_private_receipt_and_feedback(config):
    app=create_app(config,http=ProbeHTTP())
    with TestClient(app) as client:
        app.state.db.set('state','running')
        assert client.post('/v1/diagnostics',json={**body(),'allow_probe':'true'}).status_code==422
        preview=rpc(client,'tools/call',{'name':'diagnose_integration','arguments':body()})['result']['structuredContent']
        identifier,token=preview['diagnostic_id'],preview['receipt_token']
        assert client.get('/v1/diagnostics/'+identifier).status_code==401
        assert client.get('/admin/diagnostics').status_code==401
        retrieved=rpc(client,'tools/call',{'name':'get_receipt','arguments':{'order_id':identifier,'receipt_token':token}})['result']['structuredContent']
        assert retrieved['findings']==preview['findings']
        feedback=rpc(client,'tools/call',{'name':'report_diagnosis_feedback',
            'arguments':{'diagnostic_id':identifier,'receipt_token':token,'outcome':'still_blocked'}})['result']
        assert feedback['structuredContent']['outcome']=='still_blocked'
        app.state.db.set('state','paused')
        assert client.post('/v1/diagnostics',json=body()).status_code==503
        assert client.get('/v1/diagnostics/'+identifier,headers={'Authorization':'Bearer '+token}).status_code==200


@pytest.mark.parametrize('ips',[['127.0.0.1'],['1.1.1.1','10.0.0.1']])
def test_inspection_rejects_private_or_mixed_dns_before_network(config,monkeypatch,ips):
    async def run():
        monkeypatch.setattr(socket,'getaddrinfo',lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,'',(ip,443)) for ip in ips])
        net=SafeHTTP(config)
        try:
            with pytest.raises(NetworkError,match='non_public'):
                await net.inspect('https://fixture.example/mcp')
            assert net.requests==0
        finally:await net.close()
    asyncio.run(run())


def test_inspection_pins_dns_blocks_credential_headers_and_stops_on_matching_sse(config,monkeypatch):
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n\n'
            raise AssertionError('A matching response must stop the stream before waiting for more events')
    async def run():
        monkeypatch.setattr(socket,'getaddrinfo',lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,'',('1.1.1.1',443))])
        calls=[]
        def handle(request):
            calls.append(request)
            assert request.url.host=='1.1.1.1' and request.headers['host']=='fixture.example'
            assert request.extensions['sni_hostname']=='fixture.example'
            return httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Stream())
        net=SafeHTTP(config);await net.client.aclose();net.client=httpx.AsyncClient(transport=httpx.MockTransport(handle),trust_env=False)
        try:
            response=await net.inspect('https://fixture.example/mcp',body={'jsonrpc':'2.0','id':1,'method':'initialize'},rpc_id=1)
            assert response['json']['result']['ok'] is True and len(calls)==1
            with pytest.raises(NetworkError,match='header_not_allowed'):
                await net.inspect('https://fixture.example/mcp',headers={'Authorization':'Bearer fixture'})
            with pytest.raises(NetworkError,match='method_not_allowed'):
                await net.inspect('https://fixture.example/mcp',body={'method':'tools/call'})
            assert len(calls)==1
        finally:await net.close()
    asyncio.run(run())
