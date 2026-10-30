"use strict";
window.refreshBarmanJobs = async function () {
  const s = await api('/admin/jobs');
  $('jobs-state').textContent = s.running ? 'Running automatically' : s.enabled ? 'Paused' : 'Not enabled';
  $('jobs-schedule').textContent = `Search every ${s.interval_minutes} minutes · ${s.cycles} completed scans · Last scan: ${date(s.last_scan)} · Next: ${date(s.next_scan)}.`;
  $('jobs-checks').textContent = `${s.jobs_found} listings screened · ${s.funded_open} advertised funded openings · ${s.active_claims} active claims. A listing or application draft is not a booked or paid job.`;
  $('jobs-money').textContent = `Spending limit: €0. Outgoing payments disabled. Frantic reports ${s.venue_reported_earned_usd ?? 'unavailable'} USD earned; venue figures do not replace a verified settlement receipt.`;
  $('jobs-scope').textContent = s.automation;
  $('jobs-sources').textContent = Object.entries(s.source_status).map(([name, x]) => `${name}: ${x.status} (${date(x.at)})`).join(' · ') || 'Awaiting first scan';
  const alerts = $('jobs-alerts'); alerts.replaceChildren();
  for (const alert of s.alerts) {
    const li = document.createElement('li');
    li.textContent = alert.message + (alert.deadline ? ` Deadline: ${date(alert.deadline)}.` : '');
    alerts.append(li);
  }
  if (!s.alerts.length) {
    const li = document.createElement('li'); li.textContent = s.tracking_status === 'checked' ? 'No current claim action flagged.' : 'Existing-claim tracking: ' + s.tracking_status.replaceAll('_', ' '); alerts.append(li);
  }
  const table = $('jobs-list'); table.replaceChildren();
  for (const job of s.listings) {
    const row = document.createElement('tr');
    const title = document.createElement('td');
    if (job.url && new URL(job.url).protocol === 'https:') {
      const link = document.createElement('a'); link.href = job.url; link.rel = 'noopener noreferrer';
      link.target = '_blank'; link.textContent = job.title; title.append(link);
    } else title.textContent = job.title;
    row.append(title); cell(row, job.source);
    cell(row, job.amount_cents ? `${job.currency} ${(job.amount_cents / 100).toFixed(2)}` : 'No fixed cash amount');
    const status = document.createElement('td');
    const reason = document.createElement('p'); reason.textContent = `${job.state.replaceAll('_', ' ')} · ${job.reason}`; status.append(reason);
    if (job.proposal) {
      const details = document.createElement('details'), summary = document.createElement('summary'), draft = document.createElement('p');
      summary.textContent = 'Application draft · not sent'; draft.textContent = job.proposal;
      details.append(summary, draft); status.append(details);
    }
    row.append(status); table.append(row);
  }
  if (!s.listings.length) { const row = document.createElement('tr'); const c = document.createElement('td'); c.colSpan = 4; c.textContent = 'No current listings. The next scheduled scan runs automatically.'; row.append(c); table.append(row); }
  if (window.refreshBarmanProspects && s.prospecting) window.refreshBarmanProspects(s.prospecting);
};
