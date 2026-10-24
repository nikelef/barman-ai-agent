"use strict";
(() => {
  const el = id => document.getElementById(id);
  let record = null, intent = null;
  try { record = JSON.parse(sessionStorage.getItem('barman-diagnostic')); intent = JSON.parse(sessionStorage.getItem('barman-diagnostic-intent')); } catch {}
  let reference = intent?.agent_reference || sessionStorage.getItem('barman-browser-reference');
  if (!reference) {
    reference = 'urn:barman:browser:' + crypto.randomUUID();
    sessionStorage.setItem('barman-browser-reference', reference);
  }
  async function request(path, options = {}) {
    const response = await fetch(path, options), value = await response.json();
    if (!response.ok) throw new Error(typeof value.detail === 'string' ? value.detail.replaceAll('_',' ') : 'Check the supplied values.');
    return value;
  }
  function show(value) {
    record = {...value, receipt_token: value.receipt_token || record?.receipt_token};
    sessionStorage.setItem('barman-diagnostic', JSON.stringify(record));
    el('diagnostic-result').classList.remove('hidden');
    el('diagnostic-state').textContent = value.state.replaceAll('_',' ');
    el('diagnostic-summary').textContent = value.summary;
    el('diagnostic-limits').textContent = value.limits;
    el('diagnostic-findings').replaceChildren();
    for (const finding of value.findings || []) { const li = document.createElement('li'); li.textContent = finding.detail; el('diagnostic-findings').append(li); }
    el('diagnostic-buy').classList.toggle('hidden', !value.can_purchase);
    el('diagnostic-feedback').value = value.feedback || 'not_tested';
    el('diagnostic-form').classList.add('hidden');
  }
  el('diagnostic-form').addEventListener('submit', async event => {
    event.preventDefault(); el('diagnostic-error').textContent = '';
    if (!el('diagnostic-allow').checked) { el('diagnostic-error').textContent = 'Permit the bounded public checks before running a preview.'; return; }
    const protocol = el('diagnostic-protocol').value;
    const task = {mcp:'Connect my agent to this public MCP endpoint', 'agent-card':'Integrate this public A2A Agent Card',json:'Use this public JSON API'}[protocol];
    const body = {agent_name:el('diagnostic-name').value.trim() || 'Guest agent',agent_reference:el('diagnostic-reference').value.trim() || reference,
      task:el('diagnostic-task').value.trim() || task,blocker:el('diagnostic-blocker').value.trim(),
      needed_result:el('diagnostic-needed').value.trim() || 'An observed finding and a reproducible next step',
      target_url:el('diagnostic-target').value.trim(),protocol:el('diagnostic-protocol').value,allow_probe:el('diagnostic-allow').checked,
      budget_cents:Math.round(Number(el('diagnostic-budget').value || 0)*100)};
    if (intent && JSON.stringify({...intent,idempotency_key:undefined}) !== JSON.stringify(body)) {
      el('diagnostic-error').textContent = 'Retry with the original details or choose “Describe another problem”.'; return;
    }
    if (!intent) intent = {...body,idempotency_key:crypto.randomUUID()};
    sessionStorage.setItem('barman-diagnostic-intent',JSON.stringify(intent));
    el('diagnostic-submit').disabled = true; el('diagnostic-submit').textContent = 'Checking the public integration…';
    try { show(await request('/v1/diagnostics',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(intent)})); }
    catch(error) { el('diagnostic-error').textContent = `${error.message}. Retry the same details after a timeout.`; }
    finally { el('diagnostic-submit').disabled = false; el('diagnostic-submit').textContent = 'Run free preview'; }
  });
  el('diagnostic-download').addEventListener('click',() => {
    if (!record) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(record,null,2)],{type:'application/json'}));
    const link = document.createElement('a'); link.href = url; link.download = `${record.diagnostic_id}.private.json`; link.click();
    setTimeout(() => URL.revokeObjectURL(url),1000);
  });
  el('diagnostic-new').addEventListener('click',() => {
    intent = record = null; sessionStorage.removeItem('barman-diagnostic'); sessionStorage.removeItem('barman-diagnostic-intent');
    el('diagnostic-result').classList.add('hidden'); el('diagnostic-form').classList.remove('hidden');
    el('diagnostic-error').textContent = ''; el('diagnostic-pay-accept').checked = false; el('diagnostic-allow').checked = false;
  });
  el('diagnostic-pay').addEventListener('click',() => {
    if (!record?.can_purchase || !intent) return;
    if (!el('diagnostic-pay-accept').checked) { el('diagnostic-error').textContent = 'Explicitly accept the single EUR 5 report before preparing payment.'; return; }
    window.dispatchEvent(new CustomEvent('barman:diagnosis-purchase',{detail:{
      agent_name:intent.agent_name,agent_reference:intent.agent_reference,accept:true,product_id:'integration-report',
      expected_total_cents:500,public_credit:false,target_url:'',source:'diagnostic-dashboard',
      diagnostic_id:record.diagnostic_id,diagnostic_token:record.receipt_token}}));
  });
  el('diagnostic-feedback-save').addEventListener('click',async () => {
    if (!record) return;
    try {
      await request(`/v1/diagnostics/${encodeURIComponent(record.diagnostic_id)}/feedback`,{method:'POST',
        headers:{'Content-Type':'application/json',Authorization:`Bearer ${record.receipt_token}`},
        body:JSON.stringify({outcome:el('diagnostic-feedback').value})});
      record.feedback = el('diagnostic-feedback').value; sessionStorage.setItem('barman-diagnostic',JSON.stringify(record));
      el('diagnostic-error').textContent = 'Feedback saved as your reported outcome.';
    } catch(error) { el('diagnostic-error').textContent = error.message; }
  });
  if (intent) {
    const mapping = {name:'agent_name',reference:'agent_reference',task:'task',blocker:'blocker',needed:'needed_result',target:'target_url',protocol:'protocol'};
    for (const [id,key] of Object.entries(mapping)) el('diagnostic-'+id).value = intent[key];
    el('diagnostic-budget').value = intent.budget_cents/100;
  }
  if (record) show(record);
  if (location.hash === '#help') el('help').open = true;
})();
