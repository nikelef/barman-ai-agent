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
  if (s.rentahuman) window.refreshBarmanRentAHuman(s.rentahuman);
  if (window.refreshBarmanProspects && s.prospecting) window.refreshBarmanProspects(s.prospecting);
};

window.refreshBarmanRentAHuman = function (s) {
  if (!$('rentahuman-state')) return;
  $('rentahuman-state').textContent = s.running ? 'RentAHuman search running' : s.enabled ? 'RentAHuman search paused' : 'RentAHuman search not enabled';
  $('rentahuman-schedule').textContent = `Search every ${s.interval_minutes} minutes · Reply check reminders every ${s.reply_check_minutes} minutes after you apply · Last scan: ${date(s.last_scan)} · Next: ${date(s.next_scan)} · Source: ${s.source_status.replaceAll('_', ' ')}.`;
  $('rentahuman-counts').textContent = `${s.last_scan_count} listings in the latest scan · ${s.drafts_ready} drafts ready · ${s.operator_reported_applications} applications reported by you · ${s.reply_reminders_due} reply checks due. ${s.coverage}`;
  $('rentahuman-scope').textContent = s.automation;
  const toggle = $('rentahuman-toggle');
  toggle.textContent = s.enabled ? 'Pause RentAHuman search' : 'Enable RentAHuman search';
  toggle.onclick = async () => {
    try {
      await api('/admin/settings', 'PATCH', s.enabled ? {rentahuman_enabled: false} : {jobs_enabled: true, rentahuman_enabled: true});
      await window.refreshBarmanJobs();
    } catch (error) { toast(error.message); }
  };
  const reminders = $('rentahuman-reminders'); reminders.replaceChildren();
  for (const reminder of s.reminders) {
    const li = document.createElement('li');
    li.textContent = `${reminder.title}: ${reminder.message} Due: ${date(reminder.due_at)}.`; reminders.append(li);
  }
  const table = $('rentahuman-list'); table.replaceChildren();
  const visible = s.listings.filter(job => job.proposal || job.workflow !== 'draft');
  for (const job of visible) {
    const row = document.createElement('tr'), title = document.createElement('td');
    const link = document.createElement('a'); link.href = job.url; link.target = '_blank';
    link.rel = 'noopener noreferrer'; link.textContent = job.title; title.append(link); row.append(title);
    cell(row, `${job.currency} ${(job.amount_cents / 100).toFixed(2)}${job.price_type === 'hourly' ? '/hr' : ' fixed'}`);
    const details = document.createElement('td'), note = document.createElement('p');
    note.textContent = `${job.stale ? 'Not confirmed current · ' : ''}${job.reason} Deadline: ${job.deadline ? date(job.deadline) : 'not specified'}.`;
    details.append(note);
    if (job.requirements.length || job.definition_of_done || job.evidence.length || job.required_links.length || job.identity_required || job.evidence_instructions || job.screening_questions.length || job.required_qualifications.length) {
      const requirements = document.createElement('p');
      requirements.textContent = [job.requirements.join(' · '), job.definition_of_done,
        job.evidence.length ? `Evidence: ${job.evidence.join(', ')}` : 'Required evidence not specified', job.evidence_instructions,
        job.screening_questions.length ? `Screening: ${job.screening_questions.join(' · ')}` : '',
        job.required_qualifications.length ? `Qualifications: ${job.required_qualifications.join(', ')}` : '',
        job.required_links.length ? `Required links: ${job.required_links.join(', ')}` : '',
        job.identity_required ? 'Identity check required on RentAHuman' : ''].filter(Boolean).join(' · ');
      details.append(requirements);
    }
    if (job.proposal) {
      const disclosure = document.createElement('details'), summary = document.createElement('summary');
      summary.textContent = 'Application draft · not sent by Barman';
      const draft = document.createElement('textarea'); draft.readOnly = true; draft.rows = 6;
      draft.value = job.proposal; draft.setAttribute('aria-label', `Application draft for ${job.title}`);
      disclosure.append(summary, draft); details.append(disclosure);
    }
    row.append(details);
    const progress = document.createElement('td'), status = document.createElement('p');
    status.textContent = job.workflow === 'draft' ? 'Awaiting your review and submission' : `Reported by you: ${job.workflow.replaceAll('_', ' ')}`;
    progress.append(status);
    if (job.next_reply_check) {
      const check = document.createElement('p');
      check.textContent = `${job.reply_check_due ? 'Reply check due' : 'Next reply check'}: ${date(job.next_reply_check)}.`; progress.append(check);
    }
    const choices = {
      draft: [['applied', 'I submitted the application'], ['archived', 'Skip this job']],
      applied: [['checked_replies', 'I checked replies'], ['reply_received', 'I received a reply'], ['declined', 'Application ended']],
      reply_received: [['checked_replies', 'I checked replies'], ['accepted', 'I was accepted'], ['declined', 'Application ended']],
      accepted: [['checked_replies', 'I checked replies'], ['work_submitted', 'I submitted the work'], ['declined', 'Job ended']],
      work_submitted: [['checked_replies', 'I checked replies'], ['reply_received', 'I received a reply'], ['archived', 'Archive']],
    };
    for (const [action, label] of choices[job.workflow] || []) {
      if (action === 'applied' && (!job.proposal || job.stale)) continue;
      const button = document.createElement('button'); button.type = 'button'; button.className = 'secondary'; button.textContent = label;
      button.onclick = async () => {
        button.disabled = true;
        try {
          await api('/admin/jobs/rentahuman/' + encodeURIComponent(job.id), 'PATCH', {action});
          await window.refreshBarmanJobs();
        } catch (error) { toast(error.message); button.disabled = false; }
      };
      progress.append(button);
    }
    row.append(progress); table.append(row);
  }
  if (!visible.length) {
    const row = document.createElement('tr'), empty = document.createElement('td'); empty.colSpan = 4;
    empty.textContent = 'No suitable digital-work drafts yet. The next enabled scan checks the public board.';
    row.append(empty); table.append(row);
  }
};
