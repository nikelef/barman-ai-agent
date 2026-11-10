import asyncio

from fastapi.testclient import TestClient
import pytest

from barman.app import create_app
from barman.jobs import JobScout
from barman.rentahuman import API, BOARD, SNAPSHOT, RentAHumanDesk, normalize


def bounty(identifier='design123', **changes):
    return {'id': identifier, 'title': 'Design a payment conversion system',
        'description': 'Provide a technical architecture and implementation roadmap.',
        'price': 200, 'priceType': 'fixed', 'currency': 'USD', 'status': 'open',
        'location': {'isRemoteAllowed': True}, **changes}


class Board:
    def __init__(self, items=None):
        self.items = items if items is not None else [bounty()]
        self.calls = []
        self.fail = False
        self.wrong_detail = False

    async def json(self, url, body=None):
        assert body is None, 'Only anonymous public GETs are available'
        assert url == BOARD or url.startswith(API + '/')
        assert not any(word in url for word in ('messages', 'applications', 'account', 'login'))
        self.calls.append(url)
        if self.fail:
            raise RuntimeError('do not expose raw provider errors or secrets')
        if url == BOARD:
            return {'success': True, 'bounties': self.items, 'hasMore': False}
        identifier = url.rsplit('/', 1)[1]
        item = next(x for x in self.items if x['id'] == identifier)
        return {'success': True, 'bounty': {**item, 'id': 'wrong'} if self.wrong_detail else item}


def ready(db, monkeypatch):
    clock = [2000000000]
    monkeypatch.setattr('barman.rentahuman.now', lambda: clock[0])
    db.set('state', 'running')
    db.set('jobs_enabled', True)
    db.set('rentahuman_enabled', True)
    return clock


def test_public_discovery_drafts_without_applying_and_restart_preserves_cadence(db, monkeypatch):
    clock = ready(db, monkeypatch)
    board = Board()
    asyncio.run(RentAHumanDesk(db, board).cycle())
    status = RentAHumanDesk(db, board).status(private=True)
    assert len(board.calls) == 2
    assert status['drafts_ready'] == 1 and status['scans'] == 1
    job = status['listings'][0]
    assert job['proposal_status'] == 'draft_not_sent'
    assert 'AI tools' in job['proposal'] and 'Athens, Greece' in job['proposal']
    assert 'design only' in job['proposal'] and len(job['proposal']) <= 2000
    assert job['funding'] == 'unverified' and job['ai_permission'] == 'unconfirmed'
    assert job['applied_at'] == 0 and status['operator_reported_applications'] == 0
    assert status['automatic_applications'] is False and status['automatic_reply_checks'] is False
    assert status['spending_budget_cents'] == 0
    clock[0] += 3599
    asyncio.run(RentAHumanDesk(db, board).cycle())
    assert len(board.calls) == 2
    clock[0] += 1
    asyncio.run(RentAHumanDesk(db, board).cycle())
    assert len(board.calls) == 4
    assert RentAHumanDesk(db, board).status(private=True)['listings'][0]['first_seen'] == 2000000000


@pytest.mark.parametrize('changes', [
    {'location': {'isRemoteAllowed': False}},
    {'description': 'Take live photos of a wall with live capture.'},
    {'description': 'Native English speaker required for a meeting.'},
    {'description': 'Create a UGC video with your voice.'},
    {'description': 'This work is US only.'},
    {'supportedCountries': ['US', 'CA']},
    {'intakeClosedCountries': ['GR']},
    {'description': 'No AI-generated submissions.'},
    {'description': 'A referral reward for a qualifying organization.'},
    {'description': 'Python task. Buy access first.'},
    {'description': 'Send money to start this task.'},
    {'price': 0},
    {'description': 'Write fake reviews.'},
])
def test_personal_geographic_upfront_and_engagement_work_is_screened_out(changes):
    job = normalize(bounty(**changes))
    assert job['state'] == 'excluded' and not job['proposal']


def test_supported_greece_is_eligible_but_does_not_imply_ai_permission_or_funding():
    job = normalize(bounty(supportedCountries=['GR', 'GB'], requirements=['Provide a diagram'],
        completionCriteria='Architecture and failure handling', evidenceTypes=['text'],
        requiredLinks=['GitHub'], identityRequired=True, deadline='2026-11-20T10:00:00Z'))
    assert job['state'] == 'review_needed'
    assert job['evidence'] == ['text'] and job['required_links'] == ['GitHub']
    assert job['deadline'] > 0 and job['identity_required']
    assert job['funding'] == 'unverified' and job['ai_permission'] == 'unconfirmed'


def test_expired_open_listing_is_not_an_application_candidate():
    assert normalize(bounty(deadline='2020-01-01T00:00:00Z'))['state'] == 'unavailable'


def test_reminders_are_operator_reported_persisted_and_never_poll_private_messages(db, monkeypatch):
    clock = ready(db, monkeypatch)
    board = Board()
    desk = RentAHumanDesk(db, board)
    asyncio.run(desk.cycle())
    desk.record('design123', 'applied')
    applied_at = clock[0]
    clock[0] += 7201
    desk.record('design123', 'applied')
    status = RentAHumanDesk(db, board).status(private=True)
    assert status['operator_reported_applications'] == 1
    assert status['listings'][0]['applied_at'] == applied_at
    assert status['reply_reminders_due'] == 1 and status['reminders'][0]['due_at'] == applied_at + 7200
    assert len(board.calls) == 2, 'A reply reminder must not access the private inbox'
    desk.record('design123', 'checked_replies')
    assert RentAHumanDesk(db, board).status()['reply_reminders_due'] == 0
    asyncio.run(RentAHumanDesk(db, board).cycle())
    job = desk.status(private=True)['listings'][0]
    assert job['workflow'] == 'applied' and job['applied_at'] == applied_at
    assert job['reply_checked_at'] == clock[0]
    desk.record('design123', 'reply_received')
    desk.record('design123', 'accepted')
    desk.record('design123', 'work_submitted')
    assert desk.status(private=True)['listings'][0]['workflow'] == 'work_submitted'
    with pytest.raises(ValueError):
        desk.record('design123', 'applied')
    assert 'paid' not in desk.status()


def test_pause_disable_source_failure_and_empty_board_are_distinct(db, monkeypatch):
    clock = ready(db, monkeypatch)
    board = Board()
    desk = RentAHumanDesk(db, board)
    db.set('rentahuman_enabled', False)
    asyncio.run(desk.cycle())
    db.set('rentahuman_enabled', True)
    db.set('state', 'paused')
    asyncio.run(desk.cycle())
    assert board.calls == []
    db.set('state', 'running')
    asyncio.run(desk.cycle())
    desk.record('design123', 'applied')
    clock[0] += 3600
    board.fail = True
    asyncio.run(desk.cycle())
    status = desk.status(private=True)
    assert status['source_status'] == 'unavailable' and status['listings'][0]['stale']
    assert status['operator_reported_applications'] == 1 and status['last_scan_count'] == 1
    assert 'provider errors' not in str(status)
    # Repeated failures/restarts cannot create rapid retries.
    asyncio.run(RentAHumanDesk(db, board).cycle())
    assert len(board.calls) == 3
    clock[0] += 3600
    board.fail = False
    board.items = []
    asyncio.run(desk.cycle())
    status = desk.status(private=True)
    assert status['source_status'] == 'checked' and status['last_scan_count'] == 0
    assert status['operator_reported_applications'] == 1 and status['listings'][0]['stale']


def test_detail_budget_and_identity_checks_prevent_unverified_drafts(db, monkeypatch):
    ready(db, monkeypatch)
    board = Board([bounty('design' + str(i)) for i in range(25)])
    asyncio.run(RentAHumanDesk(db, board).cycle())
    status = RentAHumanDesk(db, board).status(private=True)
    assert len(board.calls) == 6 and status['last_scan_count'] == 20 and status['drafts_ready'] == 5
    board = Board([bounty('other')])
    board.wrong_detail = True
    db.set(SNAPSHOT, {})
    asyncio.run(RentAHumanDesk(db, board).cycle())
    job = next(j for j in RentAHumanDesk(db, board).status(private=True)['listings'] if j['id'] == 'other')
    assert job['state'] == 'detail_unavailable' and not job['proposal']
    with pytest.raises(ValueError):
        normalize(bounty('../applications?token=secret'))


def test_job_worker_wakes_for_rentahuman_even_between_legacy_scans(db, monkeypatch):
    clock = ready(db, monkeypatch)
    monkeypatch.setattr('barman.jobs.now', lambda: clock[0])
    db.set('jobs_interval_minutes', 1440)
    db.set('jobs_snapshot_v1', {'last_scan': clock[0]})
    board = Board()
    scout = JobScout(db, board)
    asyncio.run(scout.cycle())
    assert scout.status(private=True)['rentahuman']['drafts_ready'] == 1
    clock[0] += 3600
    assert scout.delay() == 30
    asyncio.run(scout.cycle())
    assert len(board.calls) == 4 and scout.status()['rentahuman']['scans'] == 2


def test_operator_api_rejects_auto_apply_credentials_and_private_message_fields(config):
    with TestClient(create_app(config)) as client:
        auth = {'Authorization': 'Bearer ' + config.admin_token}
        assert client.get('/admin/jobs/rentahuman').status_code == 401
        assert client.patch('/admin/jobs/rentahuman/design123', json={'action': 'applied'}).status_code == 401
        for payload in ({'rentahuman_auto_apply': True}, {'rentahuman_password': 'not-a-real-password'},
                        {'rentahuman_interval_minutes': 1}, {'rentahuman_reply_check_minutes': 1}):
            assert client.patch('/admin/settings', headers=auth, json=payload).status_code == 422
        response = client.patch('/admin/settings', headers=auth, json={
            'rentahuman_enabled': True, 'rentahuman_interval_minutes': 60, 'rentahuman_reply_check_minutes': 120})
        assert response.status_code == 200
        desk = client.app.state.jobs.rentahuman
        desk.save_job(normalize(bounty()), 2000000000)
        assert client.patch('/admin/jobs/rentahuman/design123', headers=auth,
            json={'action': 'applied', 'message': 'private reply must not be collected'}).status_code == 422
        assert client.patch('/admin/jobs/rentahuman/design123', headers=auth,
            json={'action': 'auto_apply'}).status_code == 422
        assert client.patch('/admin/jobs/rentahuman/design123', headers=auth,
            json={'action': 'applied'}).status_code == 200
        assert client.patch('/admin/jobs/rentahuman/missing', headers=auth,
            json={'action': 'applied'}).status_code == 404
        result = client.get('/admin/jobs', headers=auth).json()['rentahuman']
        assert result['operator_reported_applications'] == 1 and result['automatic_applications'] is False
        assert config.admin_token not in str(result)
