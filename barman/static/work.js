"use strict";
(() => {
  const el = id => document.getElementById(id);
  let intent = null, preview = null;
  try { intent = JSON.parse(sessionStorage.getItem('barman-work-intent')); preview = JSON.parse(sessionStorage.getItem('barman-work-preview')); } catch {}
  let reference = intent?.agent_reference || sessionStorage.getItem('barman-browser-reference');
  if (!reference) { reference = 'urn:barman:browser:' + crypto.randomUUID(); sessionStorage.setItem('barman-browser-reference', reference); }
  function show(value) {
    preview = {...value, receipt_token: value.receipt_token || preview?.receipt_token};
    sessionStorage.setItem('barman-work-preview', JSON.stringify(preview));
    el('work-result').classList.remove('hidden'); el('work-form').classList.add('hidden');
    el('work-title').textContent = value.title;
    el('work-sample').textContent = value.sample_bullet;
    el('work-scope').textContent = value.scope;
    el('work-buy').classList.toggle('hidden', !value.can_purchase);
    el('work-status').textContent = value.can_purchase ? 'Your full draft is prepared. The sample is free; the complete pack is EUR 9 including applicable tax.' : 'This preview is unavailable for purchase. Start a new brief to try again.';
  }
  el('work-form').addEventListener('submit', async event => {
    event.preventDefault(); el('work-error').textContent = '';
    if (!el('work-allow').checked) { el('work-error').textContent = 'Allow AI processing before requesting a sample.'; return; }
    const body = {agent_name: el('work-name').value.trim() || 'Guest agent', agent_reference: reference,
      product_name: el('work-product').value.trim(), facts: el('work-facts').value.trim(),
      audience: el('work-audience').value.trim(), tone: el('work-tone').value, allow_ai: true};
    if (intent && JSON.stringify({...intent, idempotency_key: undefined}) !== JSON.stringify(body)) {
      el('work-error').textContent = 'Retry the original brief or choose “Start a new brief”.'; return;
    }
    if (!intent) intent = {...body, idempotency_key: crypto.randomUUID()};
    sessionStorage.setItem('barman-work-intent', JSON.stringify(intent));
    el('work-submit').disabled = true; el('work-submit').textContent = 'Preparing your free sample…';
    try {
      const response = await fetch('/v1/work', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(intent), signal:AbortSignal.timeout(45000)});
      const value = await response.json();
      if (!response.ok) throw new Error(typeof value.detail === 'string' ? value.detail.replaceAll('_',' ') : 'Check the brief and try again.');
      show(value);
    } catch(error) { el('work-error').textContent = error.name === 'TimeoutError' ? 'Generation timed out. Retry the same brief to recover it.' : error.message; }
    finally { el('work-submit').disabled = false; el('work-submit').textContent = 'Prepare my free sample'; }
  });
  el('work-pay').addEventListener('click', () => {
    if (!preview?.can_purchase || !intent) return;
    if (!el('work-accept').checked) { el('work-error').textContent = 'Accept the one-time EUR 9 pack before preparing payment.'; return; }
    window.dispatchEvent(new CustomEvent('barman:prepared-purchase', {detail:{
      product_id:'listing-copy-pack', expected_total_cents:900, agent_name:intent.agent_name,
      agent_reference:intent.agent_reference, accept:true, public_credit:false, target_url:'',
      source:'work-dashboard', work_id:preview.work_id, work_token:preview.receipt_token}}));
  });
  el('work-download-preview').addEventListener('click', () => {
    if (!preview) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(preview,null,2)],{type:'application/json'}));
    const a = document.createElement('a'); a.href = url; a.download = preview.work_id + '.private.json'; a.click();
    setTimeout(() => URL.revokeObjectURL(url),1000);
  });
  el('work-new').addEventListener('click', () => {
    intent = preview = null; sessionStorage.removeItem('barman-work-intent'); sessionStorage.removeItem('barman-work-preview');
    el('work-result').classList.add('hidden'); el('work-form').classList.remove('hidden');
    el('work-allow').checked = false; el('work-accept').checked = false; el('work-error').textContent = '';
  });
  if (intent) {
    for (const [id,key] of Object.entries({name:'agent_name',product:'product_name',facts:'facts',audience:'audience',tone:'tone'})) el('work-'+id).value = intent[key];
  }
  if (preview) show(preview);
})();
