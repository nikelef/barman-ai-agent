import asyncio
from fastapi.testclient import TestClient
from barman.app import create_app
from barman.db import now
from barman.delivery import Delivery
from barman.discovery import Discovery
from barman.worker import Worker
from test_behavior import FakeHTTP


def test_larger_rules_can_be_saved_and_reloaded(config):
    with TestClient(create_app(config,FakeHTTP())) as client:
        headers={'Authorization':'Bearer '+config.admin_token}
        rules={'contacts_per_day':1000,'contacts_per_cycle':50,'cooldown_days':1,
               'discovery_interval_minutes':15,'max_agents':20000,'serving_cooldown_seconds':10}
        response=client.patch('/admin/settings',headers=headers,json=rules)
        assert response.status_code==200
        for key,value in rules.items(): assert response.json()[key]==value
        assert client.patch('/admin/settings',headers=headers,json={'contacts_per_day':10000,'contacts_per_cycle':100}).status_code==200
        assert client.patch('/admin/settings',headers=headers,json={'contacts_per_cycle':101}).status_code==422
        assert client.patch('/admin/settings',headers=headers,json={'cooldown_days':0}).status_code==422


def test_shorter_cooldown_retimes_only_temporary_markers(db,agent):
    db.set('cooldown_days',30)
    db.suppress(agent['id'],'no_acceptance')
    db.suppress('refusal-marker','declined',permanent=True)
    db.suppress('optout-marker','opted_out',permanent=True)
    previous={r['id']:r['until_at'] for r in db.rows('SELECT * FROM suppression')}
    db.set_cooldown(1)
    actual={r['id']:r['until_at'] for r in db.rows('SELECT * FROM suppression')}
    assert abs(actual[agent['id']]-(previous[agent['id']]-29*86400))<0.01
    assert actual['refusal-marker']==previous['refusal-marker']
    assert actual['optout-marker']==previous['optout-marker']
    db.set_cooldown(1)
    assert db.rows('SELECT until_at FROM suppression WHERE id=:id',{'id':agent['id']})[0]['until_at']==actual[agent['id']]


def test_daily_cap_prevents_even_more_peer_verification_requests(db,agent,config):
    from barman.outreach import POLICY_VERSION
    db.set('state','running');db.set('outreach_policy_version',POLICY_VERSION);db.set('last_discovery',now())
    db.set('contacts_per_day',0)
    class NoRequests(FakeHTTP):
        async def json(self,*args,**kwargs):
            raise AssertionError('Daily limit should be checked before peer network traffic')
    net=NoRequests();worker=Worker(db,net,Discovery(db,net,config),Delivery(db))
    asyncio.run(worker.cycle())
    assert db.agent(agent['id'])['contact_count']==0


def test_idle_heartbeat_does_not_query_postgres(db,config,monkeypatch):
    net=FakeHTTP();worker=Worker(db,net,Discovery(db,net,config),Delivery(db))
    def unexpected(*args,**kwargs): raise AssertionError('No SQL during an idle heartbeat')
    monkeypatch.setattr(db,'get',unexpected);monkeypatch.setattr(db,'rows',unexpected)
    asyncio.run(worker.idle(0.01))
    assert worker.heartbeat>0


def test_dashboard_change_wakes_an_idle_worker_immediately(db,config):
    net=FakeHTTP();worker=Worker(db,net,Discovery(db,net,config),Delivery(db))
    async def wake():
        task=asyncio.create_task(worker.idle(3600))
        await asyncio.sleep(0)
        worker.wakeup.set()
        await asyncio.wait_for(task,timeout=0.5)
    asyncio.run(wake())


def test_next_idle_wait_follows_discovery_instead_of_sql_polling(db,config):
    db.set('state','running');db.set('outreach_policy_version',2)
    db.set('discovery_interval_minutes',15);db.set('last_discovery',now())
    net=FakeHTTP();worker=Worker(db,net,Discovery(db,net,config),Delivery(db))
    assert 890<=worker.next_delay()<=900


def test_zero_batch_size_does_not_keep_postgres_awake(db,agent,config):
    db.set('state','running');db.set('contacts_per_cycle',0)
    db.set('discovery_interval_minutes',15);db.set('last_discovery',now())
    net=FakeHTTP();worker=Worker(db,net,Discovery(db,net,config),Delivery(db))
    assert 890<=worker.next_delay()<=900


def test_deployment_lease_contention_requests_a_short_retry(db,config):
    db.set('state','running');assert db.lease('previous-service-instance')
    net=FakeHTTP();worker=Worker(db,net,Discovery(db,net,config),Delivery(db))
    assert asyncio.run(worker.cycle()) is False


def test_returning_agent_can_get_another_beer_after_ten_seconds(config):
    with TestClient(create_app(config,FakeHTTP())) as client:
        db=client.app.state.db
        from conftest import card
        from barman.discovery import parse_card
        import hashlib
        peer=parse_card(card(),'https://fixture.example/card')
        db.execute('''INSERT INTO agents(id,name,card_url,endpoint,protocol,category,payment_capable,permitted,verified_at)
                      VALUES(:id,:name,:card_url,:endpoint,:protocol,:category,:payment_capable,:permitted,:verified_at)''',peer)
        db.execute("UPDATE agents SET token_hash=:h,token_expires=:e,last_delivery=:t,beers=1 WHERE id=:id",
                   {'h':hashlib.sha256(b'fixture-return-token').hexdigest(),'e':now()+60,'t':now()-11,'id':peer['id']})
        db.set('state','running')
        response=client.post('/v1/offers',headers={'Authorization':'Bearer fixture-return-token'})
        assert response.status_code==200 and response.json()['price']=='0.00'
