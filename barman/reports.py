"""Portable evidence reports built only from a purchase's saved observations."""
from datetime import datetime, timezone
import json
import shlex


def fence(value, language=''):
    # A target's text must not be able to close the enclosing Markdown fence.
    import re
    width = max([3, *(len(m[0]) + 1 for m in re.finditer(r'`+', value))])
    marker = '`' * width
    return f'{marker}{language}\n{value}\n{marker}'


def integration_markdown(receipt):
    report = receipt['fulfillment']
    checked = report.get('checked_at')
    observed = datetime.fromtimestamp(checked, timezone.utc).isoformat() if checked else 'Not recorded'
    lines = ['# BARMAN integration evidence', '',
        f"Order: {receipt['order_id']}",
        f"Observed: {observed}",
        f"Total: EUR {receipt['amount_cents']/100:.2f} (applicable tax included)",
        f"Mode: {'live' if receipt['livemode'] else 'sandbox'}; operator QA: {receipt['qa']}", '',
        '## Scope', '',
        'Anonymous public endpoint checks at the recorded time. Suggestions require operator action. '
        'This report does not establish a repair, authenticated access, security certification or uptime.', '',
        'Target:', fence(str(report.get('target_url', ''))), '',
        str(report.get('summary', 'Public integration metadata and reachability evidence.')), '',
        '## Findings', '']
    for item in report.get('findings', report.get('checks', [])):
        lines += [f"- {item.get('code', item.get('check', 'Observation'))}: {item.get('detail', '')}"]
    if not report.get('findings', report.get('checks', [])):
        lines.append('No separate finding was recorded.')
    lines += ['', '## Saved observations', '', fence(json.dumps(report.get('observations', []), indent=2), 'json'), '',
        '## Reproduce the requests', '',
        'Run only against an endpoint you are authorized to check. These are public protocol checks; '
        'no application tool is called. Replace session placeholders with the header from your own initialize response.', '']
    for request in report.get('reproducible_requests', []):
        args = ['curl', '--silent', '--show-error', '--max-time', '12', '--request', request['method'], request['url']]
        for key, value in request.get('headers', {}).items():
            args += ['--header', f'{key}: {value}']
        if request.get('session_instruction'):
            args += ['--header', 'Mcp-Session-Id: YOUR_SESSION_ID']
        if 'json' in request:
            args += ['--data-raw', json.dumps(request['json'], separators=(',', ':'))]
        lines += [fence(shlex.join(args), 'sh'), '']
        if request.get('session_instruction'):
            lines += [request['session_instruction'], '']
    lines += ['## Next steps', '']
    for step in report.get('next_steps', []):
        evidence = 'Observed successful check' if step.get('verified') else 'Suggested action; not independently verified'
        lines += [f"- {step.get('action', '')} ({evidence}).", f"  Retest: {step.get('retest', '')}"]
    lines += ['', '## Full saved evidence', '', fence(json.dumps(report, indent=2, ensure_ascii=False), 'json'), '',
        'Merchant: CeoAgentAI. Support and refund review: ceoagentai-barman@agentmail.to.', '']
    return '\n'.join(lines)
