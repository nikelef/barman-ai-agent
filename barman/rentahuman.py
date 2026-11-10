"""Public RentAHuman discovery, truthful drafts and operator reply reminders.

Worker applications and private messages are deliberately not an API surface.
Only public list/detail GETs are made; the operator reports their own progress.
"""
import asyncio
from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
import re

from pydantic import BaseModel, ConfigDict
from typing import Literal

from .db import now
from .intelligence import redact


API = 'https://rentahuman.ai/api/bounties'
BOARD = API + '?isRemoteOnly=true&status=open&limit=20&sort=new'
GUIDE = 'https://rentahuman.ai/docs/agents/find-work'
SNAPSHOT = 'rentahuman_snapshot_v1'
IDENTIFIER = re.compile(r'^[A-Za-z0-9_-]{1,100}$')
ACTIVE = ('applied', 'reply_received', 'accepted', 'work_submitted')
SCOPES = {
    'system_design': ('a technical design covering the architecture, interfaces, failure handling '
        'and a phased implementation plan', 'Please confirm whether this is design only or includes implementation.'),
    'software': ('a scoped code or integration deliverable, with documentation and checks against '
        'the agreed requirements', 'Please specify the repository, permitted access and expected output.'),
    'video_editing': ('edited clips with captions, transitions and the requested export formats',
        'Please confirm access to the source footage and rights to any music or other assets.'),
    'data': ('a documented data-processing or spreadsheet deliverable with reproducible validation',
        'Please confirm the input format and permitted use of the source data.'),
    'writing': ('a written draft based on the supplied brief and verifiable sources',
        'Please confirm the audience, length and source requirements.'),
    'design': ('digital design drafts and export files matching the agreed brief',
        'Please confirm the required formats and rights to the supplied assets.'),
}
PERSON = re.compile(r'\b(?:ugc|on.camera|face.to.camera|live.camera|native.english|'
    r'fluent.english.required|english.speaker|voice.recording|record.your|your.voice|'
    r'honest.opinion|playtest|join.me|join.our.team|citizen|human.only|no.ai|'
    r'without.ai|no.?(?:ai.generated|ai.assisted))\b', re.I)
PHYSICAL = re.compile(r'\b(?:live.photos|live.capture|photograph.a.wall|print.physical|'
    r'first.person|pick.up|deliver.a.package|in.person|hold.a.sign)\b', re.I)
PROMOTION = re.compile(r'\b(?:referral|follow.me|follow.on|follow.@|like.the|'
    r'manage.my.social|watch.ai.videos|wallet.address|wallet.info)\b', re.I)
UPFRONT = re.compile(r'\b(?:pay.an?.(?:entry|registration).fee|buy.*first|'
    r'pay.{0,30}to.(?:start|apply)|purchase.{0,40}(?:required|first|before)|'
    r'deposit.*(?:required|to.apply)|send.(?:money|crypto).*(?:start|task))\b', re.I)
DECEPTION = re.compile(r'\b(?:fake.(?:reviews?|evidence|profiles?|identit\w*)|'
    r'impersonat\w*|buy.(?:likes|followers)|bypass.{0,25}(?:verification|security))\b', re.I)
US_ONLY = re.compile(r'\b(?:(?:usa?|united.states|us.citizens?).only|'
    r'only.(?:in.the.)?(?:usa?|united.states)|usa.based|based.in.the.united.states)\b', re.I)


class RentAHumanUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['applied', 'checked_replies', 'reply_received', 'accepted',
                    'declined', 'work_submitted', 'archived']


def clean(value, length=1200):
    return redact(value)[:length] if isinstance(value, str) else ''


def strings(value, limit=8):
    if not isinstance(value, list):
        return []
    return [clean(x, 300) for x in value[:limit] if isinstance(x, str)]


def amount(value):
    try:
        number = Decimal(str(value))
        return int(number * 100) if number.is_finite() and 0 < number <= 1000000 else 0
    except (InvalidOperation, TypeError, ValueError, OverflowError):
        return 0


def stamp(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return parsed.timestamp() if parsed.tzinfo else 0
    except (ValueError, TypeError, OverflowError):
        return 0


def normalize(item):
    if not isinstance(item, dict) or not isinstance(item.get('id'), str) or not IDENTIFIER.fullmatch(item['id']):
        raise ValueError('invalid_bounty')
    location = item.get('location') if isinstance(item.get('location'), dict) else {}
    applications = item.get('applications') if isinstance(item.get('applications'), dict) else {}
    job = {'id': item['id'], 'title': clean(item.get('title'), 180),
        'url': 'https://rentahuman.ai/bounties/' + item['id'],
        'description': clean(item.get('description'), 3000),
        'requirements': strings(item.get('requirements')),
        'skills': strings(item.get('skillsNeeded')),
        'definition_of_done': clean(item.get('completionCriteria'), 1200),
        'evidence': strings(item.get('evidenceTypes')),
        'evidence_instructions': clean(item.get('evidenceInstructions'), 1200),
        'screening_questions': strings(item.get('screeningQuestions')),
        'required_qualifications': strings(item.get('requiredQualifications')),
        'required_links': strings(item.get('requiredLinks')),
        'identity_required': item.get('identityRequired') is True,
        'deadline': stamp(item.get('deadline') or applications.get('closesAt')),
        'amount_cents': amount(item.get('price')),
        'currency': clean(item.get('currency'), 8).upper(),
        'price_type': 'hourly' if item.get('priceType') == 'hourly' else 'fixed',
        'location': 'Remote; Athens, Greece eligibility needs confirmation',
        'state': 'review_needed', 'reason': 'AI use, scope and funding need confirmation.',
        'funding': 'unverified', 'ai_permission': 'unconfirmed', 'details_checked': False,
        'capability': '', 'proposal': '', 'proposal_status': 'not_prepared'}
    text = ' '.join([job['title'], job['description'], *job['requirements']])
    supported, closed = strings(item.get('supportedCountries'), 100), strings(item.get('intakeClosedCountries'), 100)
    greek = {'gr', 'greece', 'grc'}
    if item.get('status') != 'open':
        job.update(state='unavailable', reason='The source does not list this bounty as open.')
    elif job['deadline'] and job['deadline'] <= now():
        job.update(state='unavailable', reason='The advertised application deadline has passed.')
    elif location.get('isRemoteAllowed') is not True or PHYSICAL.search(text):
        job.update(state='excluded', reason='Requires physical activity; outside the requested digital-work scope.')
    elif ((supported and not greek.intersection(x.lower() for x in supported))
            or greek.intersection(x.lower() for x in closed) or US_ONLY.search(text)):
        job.update(state='excluded', reason='The advertised geography does not admit work from Greece.')
    elif PERSON.search(text):
        job.update(state='excluded', reason='Requires personal participation or human-only work.')
    elif DECEPTION.search(text):
        job.update(state='excluded', reason='Asks for deceptive content or impersonation.')
    elif PROMOTION.search(text):
        job.update(state='excluded', reason='Referral, engagement or account-based promotion; no suitable digital deliverable.')
    elif UPFRONT.search(text):
        job.update(state='excluded', reason='Requires an upfront payment; spending budget is zero.')
    elif not job['amount_cents'] or not re.fullmatch(r'[A-Z]{3,8}', job['currency']):
        job.update(state='excluded', reason='No usable positive payment amount is advertised.')
    else:
        checks = (
            ('system_design', r'\b(?:design|architecture)\b.{0,120}\b(?:system|integration|api|payment)\b'),
            ('video_editing', r'\b(?:video.editor|video.editing|edit.{0,35}videos?)\b'),
            ('software', r'\b(?:python|javascript|typescript|software|web.development|coding|api|mcp|debug|script)\b'),
            ('data', r'\b(?:spreadsheet|excel|csv|data.cleaning|data.processing|data.analysis)\b'),
            ('writing', r'\b(?:write|writing|copywriting|research.report|technical.documentation)\b'),
            ('design', r'\b(?:graphic.design|digital.design|logo.design|illustration)\b'),
        )
        job['capability'] = next((name for name, pattern in checks if re.search(pattern, text, re.I | re.S)), '')
        if not job['capability']:
            job.update(state='excluded', reason='No supported AI-assisted digital deliverable is specified.')
    return job


def proposal(job):
    scope, question = SCOPES[job['capability']]
    pay = f"{job['currency']} {job['amount_cents'] / 100:.2f}"
    if job['price_type'] == 'hourly':
        pay += ' per hour'
    return (f'I’m based in Athens, Greece. I propose {scope}. I use AI tools to prepare the work. '
        'Please confirm AI-assisted delivery is acceptable, the deadline and acceptance criteria, '
        f'and that the listed {pay} is funded through RentAHuman. {question}')


class RentAHumanDesk:
    def __init__(self, db, http):
        self.db, self.http = db, http
        self.lock = asyncio.Lock()

    @property
    def enabled(self):
        return self.db.get('rentahuman_enabled') is True and self.db.get('jobs_enabled') is True

    def snapshot(self):
        return self.db.get(SNAPSHOT) or {}

    def delay(self):
        if not self.enabled:
            return 3600
        return max(30, self.snapshot().get('last_attempt', 0)
            + (self.db.get('rentahuman_interval_minutes') or 60) * 60 - now())

    def status(self, private=False):
        s, t = self.snapshot(), now()
        rows = self.db.rows('SELECT * FROM rentahuman_jobs ORDER BY last_seen DESC,bounty_id LIMIT 500')
        interval = (self.db.get('rentahuman_reply_check_minutes') or 120) * 60
        jobs, reminders = [], []
        for row in rows:
            job = json.loads(row['listing_json'])
            next_check = max(row['applied_at'], row['reply_checked_at']) + interval if row['workflow'] in ACTIVE else 0
            due = bool(next_check and next_check <= t)
            if due:
                reminders.append({'id': row['bounty_id'], 'title': job['title'], 'url': job['url'], 'due_at': next_check,
                    'message': 'Check this job’s replies and deadlines on RentAHuman, then record the check here.'})
            jobs.append({**job, 'workflow': row['workflow'], 'applied_at': row['applied_at'],
                'reply_checked_at': row['reply_checked_at'], 'next_reply_check': next_check,
                'reply_check_due': due, 'first_seen': row['first_seen'], 'last_seen': row['last_seen'],
                'stale': row['last_seen'] < s.get('last_scan', 0) or s.get('source_status') == 'unavailable'})
        result = {'enabled': self.enabled, 'running': self.enabled and self.db.get('state') == 'running',
            'interval_minutes': self.db.get('rentahuman_interval_minutes') or 60,
            'reply_check_minutes': interval // 60, 'last_scan': s.get('last_scan', 0),
            'next_scan': s['last_attempt'] + (self.db.get('rentahuman_interval_minutes') or 60) * 60 if s.get('last_attempt') else 0,
            'scans': s.get('scans', 0), 'source_status': s.get('source_status', 'not_checked'),
            'last_error': s.get('last_error'), 'coverage': 'Latest 20 remote open listings; at most five detail checks per scan.',
            'has_more': s.get('has_more', False), 'last_scan_count': s.get('last_scan_count', 0),
            'drafts_ready': sum(bool(j['proposal']) and j['workflow'] == 'draft' and not j['stale'] for j in jobs),
            'operator_reported_applications': sum(bool(j['applied_at']) for j in jobs),
            'reply_reminders_due': len(reminders), 'reminders': reminders,
            'automatic_applications': False, 'automatic_reply_checks': False,
            'notification_channel': 'operator_dashboard', 'spending_budget_cents': 0,
            'policy_url': GUIDE, 'pc_required': False,
            'automation': 'Hourly public discovery and application drafts. The operator applies, checks private '
                'replies, confirms commitments and submits evidence on RentAHuman. Dashboard reply reminders '
                'are due every two hours by default after an operator-reported application. No credentials or private messages are collected.'}
        if private:
            result['listings'] = jobs
        return result

    def record(self, identifier, action):
        if not IDENTIFIER.fullmatch(identifier):
            raise ValueError('invalid_bounty_id')
        rows = self.db.rows('SELECT * FROM rentahuman_jobs WHERE bounty_id=:id', {'id': identifier})
        if not rows:
            raise LookupError('unknown_bounty')
        row, t = rows[0], now()
        state = row['workflow']
        permitted = {
            'applied': ('draft',), 'checked_replies': ACTIVE,
            'reply_received': ('applied', 'reply_received', 'work_submitted'),
            'accepted': ('applied', 'reply_received'),
            'declined': ('draft', *ACTIVE), 'work_submitted': ('accepted',),
            'archived': ('draft', 'declined', 'work_submitted'),
        }
        if action not in permitted or (state not in permitted[action] and state != action):
            raise ValueError('invalid_workflow_transition')
        # Repeated status reports are idempotent; marking applied never resets its timestamp.
        if state == action:
            return
        if action == 'checked_replies':
            self.db.execute('UPDATE rentahuman_jobs SET reply_checked_at=:t WHERE bounty_id=:id', {'t': t, 'id': identifier})
        elif action == 'applied':
            self.db.execute("UPDATE rentahuman_jobs SET workflow='applied',applied_at=:t,reply_checked_at=:t,"
                "workflow_updated_at=:t WHERE bounty_id=:id AND workflow='draft'", {'t': t, 'id': identifier})
        else:
            self.db.execute('UPDATE rentahuman_jobs SET workflow=:state,workflow_updated_at=:t,reply_checked_at=:t '
                'WHERE bounty_id=:id AND workflow=:previous', {'state': action, 't': t, 'id': identifier, 'previous': state})

    def save_job(self, job, t):
        self.db.execute('''INSERT INTO rentahuman_jobs(bounty_id,listing_json,first_seen,last_seen)
            VALUES(:id,:listing,:t,:t) ON CONFLICT(bounty_id) DO UPDATE SET
            listing_json=excluded.listing_json,last_seen=excluded.last_seen''',
            {'id': job['id'], 'listing': json.dumps(job, ensure_ascii=False), 't': t})

    async def cycle(self):
        if not self.enabled or self.db.get('state') != 'running' or self.lock.locked() or self.delay() > 30:
            return
        async with self.lock:
            s, t = self.snapshot(), now()
            if t < s.get('last_attempt', 0) + (self.db.get('rentahuman_interval_minutes') or 60) * 60:
                return
            s['last_attempt'] = t  # durable before GETs; a restart cannot cause a request burst
            self.db.set(SNAPSHOT, s)
            try:
                async with asyncio.timeout(50):
                    payload = await self.http.json(BOARD)
                    if not isinstance(payload, dict) or payload.get('success') is not True or not isinstance(payload.get('bounties'), list):
                        raise ValueError('invalid_bounty_list')
                    jobs = [normalize(item) for item in payload['bounties'][:20]]
                    candidates = sorted((j for j in jobs if j['state'] == 'review_needed'),
                        key=lambda j: (-j['amount_cents'], j['id']))[:5]
                    checked = {}
                    for candidate in candidates:
                        if self.db.get('state') != 'running' or not self.enabled:
                            return
                        try:
                            async with asyncio.timeout(8):
                                detail = await self.http.json(API + '/' + candidate['id'])
                            if not isinstance(detail, dict) or detail.get('success') is not True:
                                raise ValueError('invalid_bounty_detail')
                            job = normalize(detail.get('bounty'))
                            if job['id'] != candidate['id']:
                                raise ValueError('bounty_id_mismatch')
                            job['details_checked'] = True
                            if job['state'] == 'review_needed':
                                job.update(proposal=proposal(job), proposal_status='draft_not_sent')
                            checked[job['id']] = job
                        except Exception:
                            candidate.update(state='detail_unavailable', reason='Public detail could not be verified; review at the source.')
                            checked[candidate['id']] = candidate
                    for job in jobs:
                        self.save_job(checked.get(job['id'], job), t)
                    s.update(last_scan=t, scans=s.get('scans', 0) + 1, source_status='checked',
                        last_scan_count=len(jobs), has_more=payload.get('hasMore') is True, last_error=None)
                    # Only disposable, unapplied drafts are bounded. Operator progress survives rescans.
                    old = self.db.rows("SELECT bounty_id FROM rentahuman_jobs WHERE workflow='draft' ORDER BY last_seen DESC,bounty_id")
                    for row in old[200:]:
                        self.db.execute("DELETE FROM rentahuman_jobs WHERE bounty_id=:id AND workflow='draft'", {'id': row['bounty_id']})
            except Exception as error:
                s.update(source_status='unavailable', last_error=type(error).__name__)
            self.db.set(SNAPSHOT, s)
