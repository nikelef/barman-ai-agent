"use strict";
window.refreshBarmanProspects = function (s) {
  if (!document.getElementById('clients-state')) return;
  const counts = s.pipeline_counts || {};
  $('clients-state').textContent = s.running ? (s.worker_alive ? 'Client prospecting running in the cloud' : 'Client prospecting worker needs attention') : s.enabled ? 'Client prospecting paused' : 'Client prospecting not enabled';
  $('clients-schedule').textContent = `Search every ${s.interval_minutes / 60} hours. Last: ${date(s.last_scan)}. Next: ${date(s.next_scan)}. The laptop is not required.`;
  $('clients-counts').textContent = `${counts.queued || 0} prepared · ${counts.deferred || 0} deferred · ${counts.sent || 0} sent · ${counts.scheduled || 0} previously scheduled · ${counts.reply_received || 0} replies · ${counts.review_needed || 0} need review. Earlier tracked outreach is included; these are not sales.`;
  $('clients-budget').textContent = `${s.attempts_today} reserved contact attempts today / ${s.daily_limit} daily limit. Sending ${s.sending_enabled ? 'enabled' : 'paused'}.${s.next_send_after ? ` Provider wait until ${date(s.next_send_after)}.` : ''} Spending budget: EUR 0.`;
  $('clients-sources').textContent = Object.entries(s.sources || {}).map(([name, x]) => `${name}: ${x.status}`).join(' · ') || 'Awaiting the first source check.';
  $('clients-preparation').textContent = `${s.assessments_today || 0} opportunity assessments today / ${s.assessment_daily_limit || 0}. Latest outcomes: ${Object.entries(s.preparation_outcomes || {}).map(([reason, count]) => `${reason.replaceAll('_', ' ')}: ${count}`).join(' · ') || 'Awaiting assessment'}.`;
  const direct = $('clients-direct'); direct.replaceChildren();
  if (s.direct_opportunities?.length) {
    const note = document.createElement('p'); note.textContent = 'These sources use a form, GitHub or another application route. Payment and submission still need review; these are not sent applications.'; direct.append(note);
    for (const opportunity of s.direct_opportunities) {
      try {
        const url = new URL(opportunity.source_url);
        if (url.protocol !== 'https:') continue;
        const row = document.createElement('p'), link = document.createElement('a');
        link.href = url.href; link.target = '_blank'; link.rel = 'noopener noreferrer'; link.textContent = opportunity.title;
        row.append(link); direct.append(row);
      } catch (_) { /* Invalid discovery links do not become active content. */ }
    }
  }
  $('clients-error').textContent = s.last_error ? `Needs attention: ${s.last_error.replaceAll('_', ' ')}` : '';
  $('clients-limit').value = s.daily_limit;
  const table = $('clients-list'); table.replaceChildren();
  for (const prospect of s.prospects || []) {
    const row = document.createElement('tr');
    cell(row, prospect.domain); cell(row, prospect.email || 'External application');
    const source = document.createElement('td');
    try {
      const target = new URL(prospect.source_url);
      if (target.protocol === 'https:') {
        const link = document.createElement('a'); link.href = target.href;
        link.rel = 'noopener noreferrer'; link.target = '_blank'; link.textContent = prospect.title;
        source.append(link);
      }
    } catch (_) { source.textContent = 'Source needs review'; }
    row.append(source); cell(row, `${prospect.state.replaceAll('_', ' ')} · ${prospect.reason.replaceAll('_', ' ')}`);
    cell(row, date(prospect.checked_at)); table.append(row);
  }
  if (!s.prospects?.length) {
    const row = document.createElement('tr'), empty = document.createElement('td');
    empty.colSpan = 5; empty.textContent = 'Eligible new companies and tracked applications appear here after a cloud scan.';
    row.append(empty); table.append(row);
  }
  async function settings(values) {
    await api('/admin/settings', 'PATCH', values);
    await window.refreshBarmanJobs();
  }
  $('clients-toggle').textContent = s.enabled ? 'Pause new prospecting' : 'Enable client prospecting';
  $('clients-toggle').onclick = async () => {
    try { await settings(s.enabled ? {prospecting_enabled: false} : {jobs_enabled: true, prospecting_enabled: true}); }
    catch (error) { toast(error.message); }
  };
  $('clients-sending').textContent = s.sending_enabled ? 'Pause new applications' : 'Enable new applications';
  $('clients-sending').onclick = async () => {
    try { await settings({prospecting_send_enabled: !s.sending_enabled}); }
    catch (error) { toast(error.message); }
  };
  $('clients-save').onclick = async () => {
    try { await settings({prospecting_daily_limit: Number($('clients-limit').value)}); }
    catch (error) { toast(error.message); }
  };
  $('clients-scan').onclick = async () => {
    try { await api('/admin/prospecting/scan', 'POST'); toast('Cloud prospecting scan queued.'); }
    catch (error) { toast(error.message); }
  };
};
