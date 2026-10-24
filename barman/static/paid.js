"use strict";
(() => {
  const el = id => document.getElementById(id);
  let catalog = null, order = null, intent = null;
  try { order = JSON.parse(sessionStorage.getItem('barman-paid-order')); intent = JSON.parse(sessionStorage.getItem('barman-paid-intent')); } catch {}
  async function request(path, options = {}) {
    const response = await fetch(path, options); const value = await response.json();
    if (!response.ok) throw new Error(typeof value.detail === 'string' ? value.detail.replaceAll('_', ' ') : 'Please check the supplied values.');
    return value;
  }
  function productChanged() {
    const report = el('paid-product').value === 'integration-report';
    el('paid-target-row').classList.toggle('hidden', !report); el('paid-target').required = report;
    el('paid-credit-row').classList.toggle('hidden', report); if (report) el('paid-credit').checked = false;
    const product = catalog?.paid_products.find(p => p.id === el('paid-product').value);
    el('paid-button').disabled = !product?.available;
    el('paid-button').textContent = `Prepare €${((product?.amount_cents || (report ? 500 : 300))/100).toFixed(2)} checkout`;
    el('paid-total').textContent = product ? `Fixed total €${(product.amount_cents/100).toFixed(2)} · applicable tax included · one purchase` : 'Checking current availability…';
  }
  function show(value) {
    order = {...value, receipt_token: value.receipt_token || order?.receipt_token};
    sessionStorage.setItem('barman-paid-order', JSON.stringify(order));
    el('paid-result').classList.remove('hidden');
    el('paid-state').textContent = `${value.product_name}: ${value.status.replaceAll('_', ' ')} · €${(value.amount_cents/100).toFixed(2)} · ${value.livemode ? 'live' : 'sandbox test'}`;
    el('paid-open-checkout').classList.add('hidden');
    if (value.checkout_url) {
      const url = new URL(value.checkout_url);
      if (url.protocol === 'https:' && url.hostname === 'checkout.stripe.com') {
        el('paid-open-checkout').href = url.href; el('paid-open-checkout').classList.remove('hidden');
      }
    }
    const visible = {...order}; delete visible.receipt_token;
    el('paid-receipt').textContent = JSON.stringify(visible, null, 2);
    el('paid-copy-download').classList.toggle('hidden', value.fulfillment?.kind !== 'product-listing-copy-pack');
    el('paid-refund-form').classList.toggle('hidden', value.payment_status !== 'paid' || value.refund_requested);
    if (value.refund_requested) el('paid-state').textContent += ' · refund requested for merchant review';
  }
  async function verify() {
    if (!order) return;
    const value = await request(`/v1/purchases/${encodeURIComponent(order.order_id)}`, {headers: {Authorization: `Bearer ${order.receipt_token}`}});
    show(value);
  }
  el('paid-product').addEventListener('change', productChanged);
  window.addEventListener('barman:select-product', event => {
    if (event.detail?.product_id !== 'sponsor-round') return;
    el('checkout').open = true;
    if (order?.status === 'pending' || intent) {
      el('paid-error').textContent = 'Your existing checkout is below. Complete or cancel it before starting another.';
      (order ? el('paid-result') : el('paid-form')).scrollIntoView({behavior:'smooth',block:'center'});
      return;
    }
    el('paid-product').value = 'sponsor-round';
    productChanged();
    el('paid-form').scrollIntoView({behavior:'smooth',block:'center'});
    el('paid-name').focus();
  });
  async function preparedPurchase(event) {
    const body = event.detail;
    const errorEl = el(body.work_id ? 'work-error' : 'diagnostic-error');
    if (order?.status === 'pending') {
      errorEl.textContent = 'Complete or cancel the existing paid checkout before creating another.';
      document.getElementById('checkout').open = true; return;
    }
    if (intent && JSON.stringify({...intent,idempotency_key:undefined}) !== JSON.stringify(body)) {
      errorEl.textContent = 'Start another purchase in the payment panel before selecting a different prepared item.'; return;
    }
    if (!intent) intent = {...body,idempotency_key:crypto.randomUUID()};
    sessionStorage.setItem('barman-paid-intent',JSON.stringify(intent));
    try {
      show(await request('/v1/purchases',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(intent)}));
      document.getElementById('checkout').open = true;
      el('paid-result').scrollIntoView({behavior:'smooth',block:'center'});
    } catch(error) { errorEl.textContent = error.message; }
  }
  window.addEventListener('barman:diagnosis-purchase', preparedPurchase);
  window.addEventListener('barman:prepared-purchase', preparedPurchase);
  el('paid-form').addEventListener('submit', async event => {
    event.preventDefault(); el('paid-error').textContent = '';
    const product = catalog.paid_products.find(p => p.id === el('paid-product').value);
    const body = {product_id: product.id, expected_total_cents: product.amount_cents,
      agent_name: el('paid-name').value.trim(), agent_reference: el('paid-reference').value.trim(),
      accept: el('paid-accept').checked, public_credit: el('paid-credit').checked,
      target_url: product.id === 'integration-report' ? el('paid-target').value.trim() : '', source: 'dashboard'};
    if (!body.accept) return;
    if (intent && JSON.stringify({...intent, idempotency_key: undefined}) !== JSON.stringify(body)) {
      el('paid-error').textContent = 'An order is pending. Restore its original product and buyer details, or finish it before starting another.'; return;
    }
    if (!intent) intent = {...body, idempotency_key: crypto.randomUUID()};
    sessionStorage.setItem('barman-paid-intent', JSON.stringify(intent)); el('paid-button').disabled = true;
    try {
      show(await request('/v1/purchases', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(intent)}));
    } catch (error) { el('paid-error').textContent = `${error.message}. Retry with the same details if the request is pending.`; }
    finally { productChanged(); }
  });
  el('paid-verify').addEventListener('click', () => verify().catch(error => {el('paid-error').textContent = error.message;}));
  el('paid-download').addEventListener('click', () => {
    if (!order) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(order, null, 2)], {type:'application/json'}));
    const link = document.createElement('a'); link.href = url; link.download = `${order.order_id}.json`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  el('paid-copy-download').addEventListener('click', () => {
    const pack = order?.fulfillment?.pack;
    if (!pack || order.fulfillment.kind !== 'product-listing-copy-pack') return;
    const text = '# ' + pack.title + '\n\n' + pack.description + '\n\n' + pack.bullets.map(x => '- ' + x).join('\n') +
      '\n\n## Search snippet\n\n' + pack.meta_description + '\n\n## Social posts\n\n' + pack.social_posts.join('\n\n') +
      '\n\n## Review before publishing\n\n' + pack.review_notes.map(x => '- ' + x).join('\n') + '\n';
    const url = URL.createObjectURL(new Blob([text], {type:'text/markdown;charset=utf-8'}));
    const a = document.createElement('a'); a.href = url; a.download = 'barman-listing-copy.md'; a.click();
    setTimeout(() => URL.revokeObjectURL(url),1000);
  });
  el('paid-new').addEventListener('click', () => {
    if (order?.status === 'pending') { el('paid-error').textContent = 'Finish or cancel the existing Stripe checkout first. An unpaid checkout expires after 30 minutes.'; return; }
    intent = order = null; sessionStorage.removeItem('barman-paid-intent'); sessionStorage.removeItem('barman-paid-order');
    el('paid-result').classList.add('hidden'); el('paid-error').textContent = ''; productChanged();
  });
  el('paid-cancel').addEventListener('click', async () => {
    if (!order) return;
    try {
      show(await request(`/v1/purchases/${encodeURIComponent(order.order_id)}/cancel`, {method:'POST', headers:{Authorization:`Bearer ${order.receipt_token}`}}));
    } catch(error) { el('paid-error').textContent = error.message; }
  });
  el('paid-refund-form').addEventListener('submit', async event => {
    event.preventDefault();
    try {
      await request(`/v1/purchases/${encodeURIComponent(order.order_id)}/refund-request`, {method:'POST',
        headers:{'Content-Type':'application/json', Authorization:`Bearer ${order.receipt_token}`}, body: JSON.stringify({reason:el('paid-refund-reason').value.trim()})});
      await verify();
    } catch(error) { el('paid-error').textContent = error.message; }
  });
  (async () => {
    try {
      catalog = await request('/v1/catalog'); productChanged();
      if (location.hash === '#sponsor') el('checkout').open = true;
      el('paid-availability').textContent = catalog.paid_products.some(p => p.available) ? `Optional paid services · Stripe ${catalog.checkout.mode === 'live' ? 'live' : 'sandbox test'} · payment approved on Stripe` : 'Paid offers are awaiting activation.';
      if (intent) {
        el('paid-product').value = intent.product_id; el('paid-name').value = intent.agent_name;
        el('paid-reference').value = intent.agent_reference; el('paid-target').value = intent.target_url;
        el('paid-credit').checked = intent.public_credit; productChanged();
      }
      if (order) show(order);
      if (location.hash === '#purchase' && order) {
        el('checkout').open = true;
        for (let i = 0; i < 6; i++) {
          await verify(); if (order.status !== 'pending' && order.status !== 'paid') break;
          await new Promise(resolve => setTimeout(resolve, 2000));
        }
      }
      const sponsors = await request('/v1/sponsors');
      el('public-sponsors').textContent = sponsors.sponsors.length ? `Thanks to our sponsors: ${sponsors.sponsors.map(s => s.buyer_name).join(' · ')}` : 'The bar is ready for its first sponsor.';
    } catch(error) { el('paid-error').textContent = error.message; }
  })();
})();
