import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

class Element {
  children = [];
  textContent = '';
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren() { this.children = []; }
  setAttribute() {}
}

test('RentAHuman renders a draft without applying and progress buttons only record operator actions', async () => {
  const nodes = new Map(), calls = [];
  const node = id => {
    if (!nodes.has(id)) nodes.set(id, new Element());
    return nodes.get(id);
  };
  const context = {window: {}, $: node, date: n => String(n), toast: () => {},
    cell: (row, value) => { const td = new Element(); td.textContent = String(value); row.append(td); },
    document: {createElement: () => new Element()}, encodeURIComponent,
    api: async (path, method, payload) => { calls.push({path, method, payload}); return {}; }};
  vm.runInNewContext(readFileSync(new URL('../barman/static/jobs.js', import.meta.url), 'utf8'), context);
  context.window.refreshBarmanJobs = async () => {};
  const status = {running: true, enabled: true, interval_minutes: 60, reply_check_minutes: 120,
    last_scan: 100, next_scan: 3700, source_status: 'checked', last_scan_count: 1,
    drafts_ready: 1, operator_reported_applications: 0, reply_reminders_due: 0,
    coverage: 'Bounded search', automation: 'Public search and drafts', reminders: [], listings: [{
      id: 'safe123', title: '<img src=x onerror=alert(1)>', url: 'https://rentahuman.ai/bounties/safe123',
      currency: 'USD', amount_cents: 20000, price_type: 'fixed', stale: false,
      reason: 'AI permission unconfirmed', deadline: 0, requirements: [], evidence: [],
      required_links: [], screening_questions: [], required_qualifications: [],
      proposal: 'I propose an AI-assisted architecture draft.', workflow: 'draft', next_reply_check: 0,
    }]};
  context.window.refreshBarmanRentAHuman(status);
  assert.equal(calls.length, 0, 'Rendering must not submit an application or progress marker');
  const row = node('rentahuman-list').children[0];
  assert.equal(row.children[0].children[0].textContent, status.listings[0].title);
  const progress = row.children[3];
  const applied = progress.children.find(x => x.textContent === 'I submitted the application');
  assert.ok(applied);
  await applied.onclick();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, '/admin/jobs/rentahuman/safe123');
  assert.equal(calls[0].method, 'PATCH');
  assert.equal(calls[0].payload.action, 'applied');
  status.listings[0].stale = true;
  context.window.refreshBarmanRentAHuman(status);
  assert.equal(node('rentahuman-list').children[0].children[3].children.some(x => x.textContent === 'I submitted the application'), false);
});
