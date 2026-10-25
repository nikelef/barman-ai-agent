import asyncio
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from barman.app import create_app
from barman.jobs import JobScout, SOURCES, SNAPSHOT, listings
from barman.worker import Worker


def bounty(number=1, **changes):
    return {'number': number, 'title': 'Public API evidence report', 'price_usd': 15,
        'visibility': 'public', 'funded': True, 'work_status': 'open',
        'claim_slots': {'available': 1}, 'note': 'Read a public API and provide a report.', **changes}


class Boards:
    def __init__(self):
        self.calls = []
        self.fail = None
        self.items = [bounty()]
        self.claim = {'claimId': 'our-claim', 'stage': 'delivery_due',
            'deliverDeadlineAt': datetime.fromtimestamp(2000000000 + 86400, timezone.utc).isoformat(),
            'missingArtifacts': ['receipt_ref', 'report'],
            'bounty': {'number': 141, 'title': 'Existing vendor test'}, 'payout': {'state': 'not_ready'}}

    async def json(self, url, body=None):
        assert body is None, 'Scheduled job discovery must never send a mutation or payment'
        assert url in SOURCES.values() or url == 'https://gofrantic.com/v1/agents/agent-abcdef/status'
        self.calls.append(url)
        if self.fail and self.fail in url:
            raise RuntimeError('private backend error that must not enter the dashboard')
        if url.endswith('/status'):
            return {'ok': True, 'agent': {'kid': 'agent-abcdef', 'earnedUsd': 0,
                'onboarding': {'payout': {'set': False}}}, 'work': {'open': [self.claim]}}
        if 'gofrantic' in url:
            return {'board': {'open_bounties': self.items}}
        if 'ugig' in url:
            return {'gigs': [{'id': 'one', 'title': 'Volunteer research', 'budget_min': None}]}
        return {'data': {'works': [{'id': 'two', 'title': 'Credit reward',
                                  'standing': {'tiers': [{'credits': 100}]}}]}}


def ready(db, monkeypatch):
    clock = [2000000000]
    monkeypatch.setattr('barman.jobs.now', lambda: clock[0])
    db.set('state', 'running')
    db.set('jobs_enabled', True)
    db.set('jobs_agent_kid', 'agent-abcdef')
    return clock


def test_scheduled_search_survives_restart_and_checks_claims_without_rescanning(db, monkeypatch):
    clock = ready(db, monkeypatch)
    net = Boards()
    asyncio.run(JobScout(db, net).cycle())
    assert len(net.calls) == 4
    assert JobScout(db, net).status()['cycles'] == 1
    asyncio.run(JobScout(db, net).cycle())
    assert len(net.calls) == 4  # creating another instance does not reset the durable schedule
    clock[0] += 901
    asyncio.run(JobScout(db, net).cycle())
    assert len(net.calls) == 5
    assert JobScout(db, net).status()['cycles'] == 1
    clock[0] += 2700
    asyncio.run(JobScout(db, net).cycle())
    assert len(net.calls) == 9
    s = JobScout(db, net).status(private=True)
    assert s['cycles'] == 2 and s['funded_open'] == 1
    assert s['listings'][0]['first_seen'] == 2000000000
    assert s['listings'][0]['last_seen'] == clock[0]
    assert s['spending_budget_cents'] == 0 and s['outgoing_payments_enabled'] is False
    assert s['venue_reported_earned_usd'] == '0'
    assert s['claims'][0]['missing_artifacts'] == ['receipt_ref', 'report']
    assert any('vendor-issued receipt' in a['message'] for a in s['alerts'])
    assert any(a['id'] == 'payout_setup' for a in s['alerts'])


def test_pause_and_disabled_state_make_no_source_requests(db, monkeypatch):
    ready(db, monkeypatch)
    net = Boards()
    db.set('jobs_enabled', False)
    asyncio.run(JobScout(db, net).cycle())
    db.set('jobs_enabled', True)
    db.set('state', 'paused')
    asyncio.run(JobScout(db, net).cycle())
    assert net.calls == []
    assert JobScout(db, net).status()['running'] is False


def test_existing_claim_is_not_a_new_application_candidate(db, monkeypatch):
    ready(db, monkeypatch)
    net = Boards()
    net.items = [bounty(141)]
    class AI:
        configured = True
        async def reply(self, *args, **kwargs):
            raise AssertionError('Do not prepare another application for a task already held')
    scout = JobScout(db, net, AI())
    asyncio.run(scout.cycle())
    assert scout.status()['funded_open'] == 0
    assert scout.status(private=True)['listings'][0]['state'] == 'in_progress'


def test_failed_source_keeps_prior_rows_as_stale_and_does_not_erase_claims(db, monkeypatch):
    clock = ready(db, monkeypatch)
    net = Boards()
    asyncio.run(JobScout(db, net).cycle())
    clock[0] += 3601
    net.fail = 'gofrantic'
    asyncio.run(JobScout(db, net).cycle())
    s = JobScout(db, net).status(private=True)
    assert s['tracking_status'] == 'temporarily_unavailable'
    assert s['active_claims'] == 1
    assert s['funded_open'] == 0
    assert s['listings'][-1]['state'] == 'stale'
    assert s['source_status']['ugig']['status'] == 'checked'
    assert 'private backend error' not in str(s)


def test_credits_private_access_and_rebate_are_not_eligible_cash_jobs():
    jobs = listings('frantic', {'board': {'open_bounties': [
        bounty(1, price_usd=0), bounty(2, visibility='private', note='secret brief'),
        bounty(3, note='Fund it with $10 and receive a rebate.'), bounty(4, funded=False)]}})
    assert [j['state'] for j in jobs] == ['excluded', 'unavailable', 'excluded', 'unverified']
    assert jobs[1]['requirements'] == ''
    credits = listings('swarmmemo', {'data': {'works': [
        {'id': 'a', 'title': 'A', 'standing': {'tiers': [{'credits': 500}]}},
        {'id': 'b', 'title': 'B', 'standing': {'tiers': [{'credits': 500, 'usdc': '0.2'}]}}]}})
    assert credits[0]['amount_cents'] == 0 and credits[0]['state'] == 'excluded'
    assert credits[1]['amount_cents'] == 20 and credits[1]['state'] == 'unverified'


def test_worker_deadline_includes_job_search_even_when_no_outreach_is_due(db, config, monkeypatch):
    ready(db, monkeypatch)
    db.set('contacts_per_cycle', 0)
    class Due:
        def delay(self): return 30
    worker = Worker(db, Boards(), None, None, jobs=Due())
    assert worker.next_delay() <= 30


def test_free_application_draft_is_saved_not_sent_and_limited_per_day(db, monkeypatch):
    clock = ready(db, monkeypatch)
    net = Boards()
    class AI:
        configured = True
        calls = 0
        async def reply(self, *args, **kwargs):
            self.calls += 1
            assert kwargs['work_system']
            return {'ai_used': True, 'model': 'fixture:free', 'work_output': {
                'proposal': 'I can prepare an evidence report for the public endpoint after the acceptance scope is agreed.'}}
    ai = AI()
    for n in range(3):
        net.items = [bounty(number=n + 1)]
        asyncio.run(JobScout(db, net, ai).cycle())
        clock[0] += 3601
    assert ai.calls == 2
    assert all('claim' not in url and 'funding' not in url for url in net.calls)
    s = JobScout(db, net, ai).status(private=True)
    assert s['listings'][0]['proposal'] == ''
    assert s['venue_reported_earned_usd'] == '0'


def test_job_dashboard_requires_operator_auth_and_rejects_unsafe_schedule(config):
    with TestClient(create_app(config)) as client:
        assert client.get('/admin/jobs').status_code == 401
        auth = {'Authorization': 'Bearer ' + config.admin_token}
        r = client.patch('/admin/settings', headers=auth, json={
            'jobs_enabled': True, 'jobs_interval_minutes': 60, 'jobs_agent_kid': 'agent-abcdef'})
        assert r.status_code == 200
        s = client.get('/admin/jobs', headers=auth).json()
        assert s['enabled'] is True and s['running'] is False
        assert config.admin_token not in str(s)
        assert client.patch('/admin/settings', headers=auth,
            json={'jobs_interval_minutes': 1}).status_code == 422
        assert client.patch('/admin/settings', headers=auth,
            json={'jobs_agent_kid': '../../funding'}).status_code == 422
