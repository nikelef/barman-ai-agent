"use strict";
window.refreshBarmanInbox = async function () {
  const s = await api('/admin/inbox');
  $('inbox-state').textContent = s.running ? 'Work inbox running' : s.configured ? 'Work inbox paused' : 'Work inbox not connected';
  $('inbox-address').textContent = s.inbox || 'Awaiting connection';
  $('inbox-schedule').textContent = `Arrival notifications plus checks every ${s.poll_minutes} minutes while the service is awake. Last check: ${date(s.last_poll)}. ${s.polls} checks completed. Free hosting may delay a cold start.`;
  $('inbox-replies').textContent = `${s.replies_today} reply attempts today / ${s.daily_limit} limit. Automatic replies ${s.auto_reply ? 'enabled' : 'paused'}.`;
  $('inbox-scope').textContent = s.scope + ' Proton is not connected; only mail delivered to the address above can be processed.';
  $('inbox-error').textContent = s.last_error ? `Inbox needs attention: ${s.last_error.replaceAll('_', ' ')}` : '';
  const list = $('inbox-attention'); list.replaceChildren();
  for (const item of s.attention) {
    const li = document.createElement('li');
    li.textContent = `${item.reason.replaceAll('_', ' ')} · ${date(item.at)} · message ${item.id}`;
    list.append(li);
  }
  if (!s.attention.length) {
    const li = document.createElement('li'); li.textContent = 'No messages currently flagged for review.'; list.append(li);
  }
  const toggle = $('inbox-toggle'); toggle.textContent = s.auto_reply ? 'Pause automatic replies' : 'Resume automatic replies';
  toggle.onclick = async () => {
    await api('/admin/settings', {method: 'PATCH', body: JSON.stringify({inbox_auto_reply: !s.auto_reply})});
    await window.refreshBarmanInbox();
  };
};
