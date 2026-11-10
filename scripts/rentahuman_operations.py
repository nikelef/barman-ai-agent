"""Run a bounded public scan or manage the existing hosted RentAHuman job desk.

Uses Barman's existing operator credential locally, never RentAHuman credentials.
No command applies for jobs, reads private messages, sends email or moves money.
"""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import httpx

from barman import __version__
from barman.config import Config
from barman.db import Database
from barman.network import SafeHTTP
from barman.rentahuman import RentAHumanDesk


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / '.local/rentahuman'


def save(name, value):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def summary(status):
    fields = ('enabled', 'running', 'source_status', 'last_scan', 'next_scan', 'scans',
        'last_scan_count', 'drafts_ready', 'operator_reported_applications',
        'reply_check_minutes', 'reply_reminders_due', 'automatic_applications',
        'automatic_reply_checks', 'notification_channel', 'spending_budget_cents')
    return {key: status.get(key) for key in fields}


async def public_scan():
    cfg = Config(data_dir=OUTPUT / 'public-scan-state', database_url='', autostart=False,
        admin_token='', openrouter_api_key='', agentmail_api_key='', community_api_key='',
        stripe_enabled=False, stripe_secret_key='')
    cfg.prepare()
    db, net = Database(cfg), SafeHTTP(cfg)
    try:
        for key, value in {'state': 'running', 'jobs_enabled': True, 'rentahuman_enabled': True}.items():
            db.set(key, value)
        desk = RentAHumanDesk(db, net)
        await desk.cycle()
        status = desk.status(private=True)
        save('latest-public-scan.json', status)
        lines = ['# RentAHuman public scan', '',
            'Applications are drafts only. Submit and check private replies on RentAHuman yourself.', '',
            'Source status: ' + status['source_status'], '']
        for job in status['listings']:
            if job['proposal']:
                lines.extend(['## ' + job['title'], '', job['url'], '',
                    f"Listed pay: {job['currency']} {job['amount_cents'] / 100:.2f} ({job['price_type']}).",
                    'Funding and AI permission unconfirmed. Deadline: ' + (str(job['deadline']) if job['deadline'] else 'not specified'),
                    '', job['proposal'], ''])
        (OUTPUT / 'latest-drafts.md').write_text('\n'.join(lines), encoding='utf-8')
        print(json.dumps({'mode': 'public_scan', **summary(status), 'drafts_file': str(OUTPUT / 'latest-drafts.md')}))
        return 0 if status['source_status'] == 'checked' else 2
    finally:
        await net.close()
        db.engine.dispose()


async def hosted(action):
    cloud = json.loads((ROOT / '.local/cloud-env.json').read_text(encoding='utf-8'))
    base = cloud['BARMAN_CLOUD_URL'].rstrip('/')
    if base != 'https://barman-ai-agent.onrender.com':
        raise ValueError('unexpected_barman_host')
    async with httpx.AsyncClient(base_url=base, timeout=45, trust_env=False, follow_redirects=False,
            headers={'Authorization': 'Bearer ' + cloud['BARMAN_ADMIN_TOKEN']}) as client:
        async def request(method, path, **kwargs):
            response = await client.request(method, path, **kwargs)
            if response.status_code >= 300:
                raise ValueError(f'{method} {path}: HTTP {response.status_code}')
            return response

        catalog = (await request('GET', '/v1/catalog')).json()
        metrics = (await request('GET', '/admin/metrics')).json()
        if action == 'baseline':
            result = {'version': catalog['version'], 'state': metrics['state'],
                'worker': metrics['worker'], 'scheduler': metrics['scheduler'],
                'rentahuman_supported': bool(metrics['jobs'].get('rentahuman'))}
            save('baseline.json', result)
            print(json.dumps(result))
            return 0
        if catalog['version'] != __version__:
            raise ValueError('new_barman_version_not_live')
        if action == 'activate':
            before = (await request('GET', '/admin/settings')).json()
            settings = {'jobs_enabled': True, 'rentahuman_enabled': True,
                'rentahuman_interval_minutes': 60, 'rentahuman_reply_check_minutes': 120}
            journal = {'phase': 'activation_intent', 'at': datetime.now(timezone.utc).isoformat(),
                'before': {key: before.get(key) for key in settings}, 'settings': settings}
            save('activation.private.json', journal)
            actual = (await request('PATCH', '/admin/settings', json=settings)).json()
            if not all(actual.get(key) == value for key, value in settings.items()):
                raise ValueError('settings_readback_mismatch')
            journal['phase'] = 'enabled'
            save('activation.private.json', journal)
        status = (await request('GET', '/admin/jobs/rentahuman')).json()
        if action == 'verify':
            if not status['enabled'] or not status['running'] or status['source_status'] != 'checked' or not status['scans']:
                raise ValueError('waiting_for_successful_hosted_scan')
            js = await request('GET', '/static/jobs.js')
            if hashlib.sha256(js.content).digest() != hashlib.sha256((ROOT / 'barman/static/jobs.js').read_bytes()).digest():
                raise ValueError('deployed_javascript_mismatch')
            dashboard = await request('GET', '/dashboard')
            if 'id="rentahuman-list"' not in dashboard.text:
                raise ValueError('dashboard_missing_job_desk')
            unauthenticated = await client.get('/admin/jobs/rentahuman', headers={'Authorization': ''})
            if unauthenticated.status_code != 401:
                raise ValueError('operator_authentication_failed')
            if status['automatic_applications'] or status['automatic_reply_checks'] or status['spending_budget_cents']:
                raise ValueError('unexpected_automation_authority')
            if not metrics['worker']['alive'] or not metrics['scheduler']['healthy']:
                raise ValueError('hosted_worker_or_scheduler_not_healthy')
        save('hosted-status.private.json', {'checked_at': datetime.now(timezone.utc).isoformat(),
            'version': catalog['version'], 'worker': metrics['worker'], 'scheduler': metrics['scheduler'],
            'rentahuman': status, 'verified': action == 'verify'})
        print(json.dumps({'version': catalog['version'], 'action': action, **summary(status),
            'worker_alive': metrics['worker']['alive'], 'scheduler_healthy': metrics['scheduler']['healthy']}))
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('public-scan', 'baseline', 'activate', 'status', 'verify'))
    action = parser.parse_args().action
    try:
        return asyncio.run(public_scan() if action == 'public-scan' else hosted(action))
    except Exception as error:
        # Exception messages from HTTP/database clients can contain private connection details.
        message = str(error) if type(error) is ValueError else type(error).__name__
        print(json.dumps({'action': action, 'status': 'not_verified', 'reason': message}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
