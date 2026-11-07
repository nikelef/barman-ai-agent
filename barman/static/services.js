"use strict";
(() => {
  const legacy = new Set(['#work', '#checkout', '#help', '#talk', '#jobs', '#payments', '#regulars', '#operations', '#micro-earnings']);
  if (location.pathname === '/' && legacy.has(location.hash)) {
    location.replace('/dashboard' + location.hash); return;
  }
  const el = id => document.getElementById(id);
  const storageKey = 'barman-service-desk-v1';
  let saved = {}, available = false, verifiedOrder = null;
  try {
    saved = JSON.parse(sessionStorage.getItem(storageKey) || '{}') || {};
    sessionStorage.setItem(storageKey, JSON.stringify(saved));
  } catch {
    el('desk-error').textContent = 'Enable storage for this tab to keep private receipt access and safely retry requests.';
    el('desk-run').disabled = true; return;
  }
  const persist = () => sessionStorage.setItem(storageKey, JSON.stringify(saved));
  const uuid = () => crypto.randomUUID();
  const bearer = token => ({Authorization: 'Bearer ' + token});
  const pending = () => saved.requestPending || saved.order?.status === 'pending' || (saved.purchaseIntent && !saved.order);
  async function api(path, options = {}) {
    const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 60000);
    try {
      const response = await fetch(path, {credentials: 'omit', cache: 'no-store', ...options, signal: controller.signal});
      let data;
      try { data = await response.json(); } catch { throw new Error('Service response unavailable. Retry this same request.'); }
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail.replaceAll('_', ' ') : 'Check the supplied values and try again.');
      return data;
    } finally { clearTimeout(timer); }
  }
  const post = (path, body, headers = {}) => api(path, {method: 'POST', headers: {'Content-Type': 'application/json', ...headers}, body: JSON.stringify(body)});
  function download(name, body, type) {
    const url = URL.createObjectURL(new Blob([body], {type})), link = document.createElement('a');
    link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function preview(value) {
    el('desk-preview').hidden = false;
    el('preview-title').textContent = value.can_purchase ? 'An actionable issue was observed.' : 'Your public check is complete.';
    el('preview-summary').textContent = value.summary;
    el('preview-findings').replaceChildren();
    for (const finding of value.findings || []) {
      const item = document.createElement('li'); item.textContent = finding.detail; el('preview-findings').append(item);
    }
    el('desk-buy').hidden = !value.can_purchase;
    el('desk-pay').disabled = !available || !el('desk-price-consent').checked;
    if (saved.order?.status === 'fulfilled' && saved.purchaseIntent?.diagnostic_id === value.diagnostic_id) el('desk-buy').hidden = true;
  }
  function displayOrder(value, verified = false) {
    if (!/^buy_[a-f0-9]{32}$/.test(value.order_id) || value.product_id !== 'integration-report' || value.amount_cents !== 500 || value.currency !== 'EUR') throw new Error('The returned purchase does not match this €5 report.');
    saved.order = {...value, receipt_token: value.receipt_token || saved.order?.receipt_token}; persist();
    verifiedOrder = verified ? saved.order : null;
    el('purchase').hidden = false;
    el('purchase-title').textContent = value.payment_status === 'paid' && value.status === 'fulfilled' ? 'Your evidence report is ready.' : 'Your private report purchase';
    el('purchase-status').textContent = `€5.00 · ${value.status.replaceAll('_', ' ')} · ${value.livemode ? 'live' : 'sandbox test'}${value.qa ? ' · operator QA' : ''}${value.refund_requested ? ' · refund review requested' : ''}`;
    el('desk-checkout').hidden = true; el('desk-checkout').removeAttribute('href');
    if (value.status === 'pending' && value.checkout_url) {
      const url = new URL(value.checkout_url);
      if (url.protocol !== 'https:' || url.hostname !== 'checkout.stripe.com' || url.username || url.password || (url.port && url.port !== '443')) throw new Error('Checkout must use the verified Stripe host.');
      el('desk-checkout').href = url.href; el('desk-checkout').hidden = false;
    }
    const fulfilled = verified && value.status === 'fulfilled' && value.payment_status === 'paid' && !!value.fulfillment;
    el('desk-download').hidden = !fulfilled; el('desk-json').hidden = !fulfilled;
    el('desk-verify').disabled = false; el('desk-recovery').disabled = false;
    el('desk-cancel').hidden = value.status !== 'pending';
    el('desk-refund').hidden = value.payment_status !== 'paid' || value.refund_requested;
    if (saved.preview) preview(saved.preview);
  }
  async function verify() {
    if (!saved.order) return;
    const value = await api('/v1/purchases/' + saved.order.order_id, {headers: bearer(saved.order.receipt_token)});
    displayOrder(value, true);
  }
  async function purchaseAction(button, action) {
    button.disabled = true; el('purchase-error').textContent = '';
    try { await action(); } catch (error) { el('purchase-error').textContent = error.message; }
    finally { button.disabled = false; }
  }
  el('desk-form').addEventListener('submit', async event => {
    event.preventDefault(); el('desk-error').textContent = '';
    if (pending()) { el('desk-error').textContent = 'Complete or cancel your existing checkout before starting another check.'; return; }
    if (!el('desk-consent').checked) { el('desk-error').textContent = 'Public-check permission is required.'; return; }
    const target = el('desk-url').value.trim();
    try {
      const url = new URL(target);
      if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) throw new Error();
    } catch { el('desk-error').textContent = 'Use a public HTTPS URL without credentials, query parameters or fragments.'; return; }
    el('desk-run').disabled = true; el('desk-run').textContent = 'Checking the public endpoint…';
    try {
      const fields = {target_url: target, protocol: el('desk-protocol').value, agent_name: el('desk-name').value.trim() || 'Guest', blocker: el('desk-blocker').value.trim()};
      const formKey = JSON.stringify(fields);
      if (saved.formKey !== formKey || !saved.previewIntent) {
        saved.buyerReference ||= 'urn:barman:desk:' + uuid();
        saved.previewIntent = {...fields, agent_reference: saved.buyerReference, task: 'Connect to this public endpoint', needed_result: 'Public evidence and reproducible integration next steps', allow_probe: true, budget_cents: 500, idempotency_key: uuid()};
        saved.formKey = formKey; saved.preview = null; saved.purchaseIntent = null; persist();
      }
      const value = await post('/v1/diagnostics', saved.previewIntent);
      saved.preview = value; persist(); preview(value);
    } catch (error) { el('desk-error').textContent = error.message + ' Retry the same input to reuse your request.'; }
    finally { el('desk-run').disabled = false; el('desk-run').textContent = 'Get my free preview ↗'; }
  });
  el('desk-price-consent').addEventListener('change', () => { if (saved.preview) preview(saved.preview); });
  el('desk-pay').addEventListener('click', async () => {
    if (!available || !saved.preview?.can_purchase || !el('desk-price-consent').checked) return;
    el('desk-pay').disabled = true; el('desk-error').textContent = '';
    try {
      if (saved.order?.status === 'pending') { el('purchase').scrollIntoView(); return; }
      if (!saved.purchaseIntent) {
        saved.purchaseIntent = {product_id: 'integration-report', expected_total_cents: 500, agent_name: saved.previewIntent.agent_name, agent_reference: saved.buyerReference, accept: true, idempotency_key: uuid(), source: 'service-desk', diagnostic_id: saved.preview.diagnostic_id, diagnostic_token: saved.preview.receipt_token};
        persist(); // Save before a network send: a timeout must reuse this exact order intent.
      }
      saved.requestPending = true; persist();
      displayOrder(await post('/v1/purchases', saved.purchaseIntent));
      saved.requestPending = false; persist();
      el('purchase').scrollIntoView({behavior: 'smooth'});
    } catch (error) { el('desk-error').textContent = error.message + ' Use this same button to retry your existing purchase.'; }
    finally { if (saved.preview) preview(saved.preview); }
  });
  el('desk-new').addEventListener('click', () => {
    if (pending()) { el('desk-error').textContent = 'Complete or cancel your existing checkout first.'; return; }
    saved.preview = saved.previewIntent = saved.formKey = saved.purchaseIntent = null; persist();
    el('desk-preview').hidden = true; el('desk-price-consent').checked = false; el('desk-error').textContent = ''; el('desk-url').focus();
  });
  el('desk-verify').addEventListener('click', () => purchaseAction(el('desk-verify'), verify));
  el('desk-cancel').addEventListener('click', () => purchaseAction(el('desk-cancel'), async () => {
    const value = await post('/v1/purchases/' + saved.order.order_id + '/cancel', {}, bearer(saved.order.receipt_token));
    displayOrder(value, true);
    if (value.status === 'expired') { saved.purchaseIntent = null; persist(); }
  }));
  el('desk-download').addEventListener('click', () => purchaseAction(el('desk-download'), async () => {
    if (!verifiedOrder) return;
    const response = await fetch('/v1/purchases/' + saved.order.order_id + '/report.md', {credentials: 'omit', cache: 'no-store', headers: bearer(saved.order.receipt_token)});
    if (!response.ok) throw new Error('The paid report could not be retrieved. Check payment and try again.');
    download('barman-integration-report.md', await response.text(), 'text/markdown;charset=utf-8');
  }));
  el('desk-json').addEventListener('click', () => { if (verifiedOrder?.fulfillment) download('barman-evidence.json', JSON.stringify(verifiedOrder.fulfillment, null, 2), 'application/json'); });
  el('desk-recovery').addEventListener('click', () => {
    if (!saved.order?.receipt_token) return;
    download('barman-private-purchase.json', JSON.stringify({format: 'barman-service-desk-recovery-v1', origin: location.origin, order_id: saved.order.order_id, receipt_token: saved.order.receipt_token}, null, 2), 'application/json');
  });
  el('desk-restore').addEventListener('change', () => purchaseAction(el('desk-restore'), async () => {
    const file = el('desk-restore').files[0];
    if (pending()) throw new Error('Resolve the current checkout before restoring a different purchase.');
    if (!file || file.size > 4096) throw new Error('Choose the small private recovery JSON file saved from this site.');
    const data = JSON.parse(await file.text());
    if (data.format !== 'barman-service-desk-recovery-v1' || data.origin !== location.origin || !/^buy_[a-f0-9]{32}$/.test(data.order_id) || !/^[a-f0-9]{64}$/.test(data.receipt_token)) throw new Error('This is not a valid purchase recovery file for this site.');
    // Verify the restored pair before replacing any purchase already held by this tab.
    const value = await api('/v1/purchases/' + data.order_id, {headers: bearer(data.receipt_token)});
    displayOrder({...value, receipt_token: data.receipt_token}, true);
  }));
  el('desk-refund-send').addEventListener('click', () => purchaseAction(el('desk-refund-send'), async () => {
    const reason = el('desk-refund-reason').value.trim();
    if (reason.length < 5) throw new Error('Add a brief reason for merchant review.');
    await post('/v1/purchases/' + saved.order.order_id + '/refund-request', {reason}, bearer(saved.order.receipt_token));
    await verify();
  }));
  function recoveryPanel() {
    if (location.hash === '#purchase' && !saved.order) {
      el('purchase').hidden = false; el('purchase-title').textContent = 'Restore your purchase';
      el('purchase-status').textContent = 'Choose your private recovery file to retrieve the verified payment and report.';
      el('desk-verify').disabled = true; el('desk-recovery').disabled = true;
    }
  }
  window.addEventListener('hashchange', recoveryPanel); recoveryPanel();
  if (saved.previewIntent) {
    el('desk-url').value = saved.previewIntent.target_url; el('desk-protocol').value = saved.previewIntent.protocol;
    el('desk-name').value = saved.previewIntent.agent_name; el('desk-blocker').value = saved.previewIntent.blocker;
  }
  if (saved.order) verify().catch(error => { el('purchase').hidden = false; el('purchase-error').textContent = error.message; });
  api('/v1/catalog').then(catalog => {
    const product = catalog.paid_products.find(p => p.id === 'integration-report');
    available = product?.available && product.amount_cents === 500 && product.currency === 'EUR' && catalog.bar_state === 'running';
    el('desk-run').disabled = catalog.bar_state !== 'running';
    el('desk-availability').textContent = available ? 'Free preview available. Optional €5 report paid through Stripe.' : 'Paid reports are currently unavailable. No payment will be requested.';
    if (saved.preview) preview(saved.preview);
  }).catch(() => { el('desk-availability').textContent = 'Availability check failed. You may retry the free preview; paid checkout is disabled.'; });
})();
