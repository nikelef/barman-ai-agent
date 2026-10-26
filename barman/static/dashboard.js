"use strict";
const $ = id => document.getElementById(id);
const fields = ["contacts_per_day", "contacts_per_cycle", "discovery_interval_minutes", "storage_cap_mb", "retention_days", "cooldown_days", "serving_cooldown_seconds", "max_agents", "tagline"];
let authenticated = false;
function toast(message) { $("toast").textContent = message; $("toast").style.display = "block"; setTimeout(() => { $("toast").style.display = "none"; }, 5000); }
async function api(path, method = "GET", data) {
  const r = await fetch(path, { method, credentials: "same-origin", headers: data ? { "Content-Type": "application/json" } : {}, body: data ? JSON.stringify(data) : undefined });
  const result = await r.json();
  if (!r.ok) { if (r.status === 401) { authenticated = false; $("login").classList.remove("hidden"); $("dashboard").classList.add("hidden"); } throw new Error(typeof result.detail === "string" ? result.detail : "Please check the supplied values."); }
  return result;
}
const bytes = n => n < 1048576 ? `${(n / 1024).toFixed(0)} KB` : `${(n / 1048576).toFixed(1)} MB`;
const date = n => n ? new Date(n * 1000).toLocaleString() : "Awaiting first cycle";
function cell(row, value) { const td = document.createElement("td"); td.textContent = String(value); row.appendChild(td); }
async function refresh(loadSettings = false) {
  try {
    const m = await api("/admin/metrics"); authenticated = true;
    $("login").classList.add("hidden"); $("dashboard").classList.remove("hidden");
    const values = { discovered: m.lifetime_agents_discovered, beers: m.free_beers_delivered, returning: m.returning_customers, conversion: `${m.conversion_rate}%`, capable: m.purchasing_capable_agents, authorized: m.authorized_buyers, prospects: m.future_paying_prospects, permitted: m.permitted_contacts, cost: `€${m.monthly_cost_eur}`, contacted: m.agents_contacted, offers: m.offers_sent || 0, conversations: m.successful_conversations, health: m.worker.alive ? "Worker active" : "Worker offline", "last-discovery": date(m.last_discovery), storage: `${bytes(m.storage.database_bytes)} · ${m.storage.backend}`, available: bytes(m.storage.available_bytes), hosting: m.hosting };
    for (const [k, v] of Object.entries(values)) $(k).textContent = v;
    $("actual-revenue").textContent = `€${m.revenue_eur || '0.00'}`;
    const commerce = m.commerce || {};
    const pilot = m.diagnostics || {};
    const work = m.work || {};
    const micro = m.microservices || {};
    $('micro-status').textContent = micro.available ? 'Small agent purchases available' : 'Small agent purchases paused or unconfigured';
    $('micro-received').textContent = `${micro.received_usdc || '0'} USDC`;
    $('micro-buyers').textContent = micro.distinct_payers || 0;
    $('micro-sales').textContent = micro.paid_orders || 0;
    $('micro-evidence').textContent = `Prepared quotes: ${micro.quotes || 0} · Operator QA: ${micro.qa_quotes || 0}. ${micro.evidence || 'Only verified customer payments count.'}`;
    $('work-metrics').textContent = `Copy briefs: ${work.requests || 0} · Prepared drafts: ${work.prepared || 0} · Confirmed live customer payments: ${work.paid_orders || 0} · Operator QA excluded: ${work.qa_requests || 0}.`;
    $('pilot-requests').textContent = pilot.requests || 0;
    $('pilot-requesters').textContent = pilot.declared_requesters || 0;
    $('pilot-actionable').textContent = pilot.actionable_previews || 0;
    $('pilot-unblocked').textContent = pilot.requester_reported_unblocked || 0;
    $('pilot-paid').textContent = pilot.confirmed_paid_reports || 0;
    $('pilot-note').textContent = `Operator QA excluded: ${pilot.qa_requests || 0}. Feedback and identities are self-declared; neither proves a repair or payment. Free previews are kept for ${pilot.retention_days || 30} days. Findings: ${Object.entries(pilot.problems || {}).map(([k,v]) => `${k.replaceAll('_',' ')} ${v}`).join(' · ') || 'Awaiting submitted problems'}.`;
    const ai = m.intelligence || {}, totals = ai.totals || {}, provider = ai.provider_allowance || {};
    $('ai-state').textContent = (ai.status || 'unavailable').replaceAll('_', ' ');
    $('ai-replies').textContent = `${totals.successes || 0} / ${totals.requests || 0}`;
    const qaAI = ai.qa_totals || {};
    $('ai-tokens').textContent = `${(totals.prompt_tokens || 0) + (qaAI.prompt_tokens || 0)} / ${(totals.completion_tokens || 0) + (qaAI.completion_tokens || 0)}`;
    const quota = provider.daily;
    $('ai-allowance').textContent = quota ? `${quota.remaining} remaining / ${quota.limit} · checked ${date(provider.checked_at)}` : 'Provider enforced · exact quota not reported by this key';
    $('ai-detail').textContent = `${ai.router || 'openrouter/free'} · Free models only; no paid fallback or application daily cap. Basic replies: ${totals.fallbacks || 0}. Filtered protocol answers, including QA: ${(totals.filtered_replies || 0) + (qaAI.filtered_replies || 0)}. Operator QA requests: ${ai.qa_totals?.requests || 0}. Provider confirmed zero cost: ${totals.zero_cost_confirmations || 0} public / agent completions. Cost unreported: ${totals.cost_unreported || 0}. Last AI success: ${date(ai.last_success?.at)}${ai.retry_at ? ` · Retry after ${date(ai.retry_at)}` : ''}. No model calls while idle. Token use is real even when its price is zero.`;
    $('ai-needs').textContent = 'Needs expressed in AI conversations: ' + (Object.entries(totals).filter(([k]) => k.startsWith('need-')).map(([k,v]) => `${k.slice(5)} ${v}`).join(' · ') || 'Awaiting conversations');
    $("paid-count").textContent = commerce.live_paid_orders || 0;
    $("paid-revenue").textContent = `€${((commerce.gross_received_cents || 0)/100).toFixed(2)} / €${((commerce.refunded_cents || 0)/100).toFixed(2)}`;
    $("paid-qa").textContent = `Operator QA: ${commerce.qa_orders || 0} · Sandbox orders: ${commerce.sandbox_orders || 0} · Pending: ${commerce.pending_orders || 0} · Refund reviews: ${commerce.refund_requests || 0}. Tests and unpaid checkout links are excluded from live customer receipts.`;
    $("worker-status").textContent = m.worker.alive ? m.state.charAt(0).toUpperCase() + m.state.slice(1) : "Offline";
    $("status-dot").className = m.state === "running" && m.worker.alive ? "running" : "";
    $("worker-error").textContent = m.worker.last_error ? `Worker recovery status: ${m.worker.last_error}` : `Last heartbeat: ${date(m.worker.heartbeat)} · Data storage: ${bytes(m.storage.data_bytes)} / ${bytes(m.storage.cap_bytes)} · Contact budget: ${m.customer_contact_seconds || 10}s`;
    if (m.scheduler?.provider === "neon-functions") $("hosting").textContent = `${m.hosting} Cloud wake check every ${m.scheduler.interval_minutes || 15} minutes: ${m.scheduler.status}; last check ${date(m.scheduler.last_check)}.`;
    $("accepted").textContent = m.offers_accepted || 0;
    const checkout = m.checkout || {};
    $("checkout-live").textContent = checkout.live_zero_checkouts || 0;
    $("checkout-sandbox").textContent = checkout.sandbox_zero_checkouts || 0;
    $("checkout-qa").textContent = checkout.qa_checkouts || 0;
    $("checkout-pending").textContent = checkout.pending_checkouts || 0;
    $("checkout-status").textContent = `${checkout.merchant || "CeoAgentAI"} · Stripe ${checkout.mode === "live" ? "live" : "sandbox"} · ${(checkout.status || "not configured").replaceAll("_", " ")} · ${checkout.account_name || checkout.api_account_id || "account not configured"}`;
    $("stripe-live-status").textContent = checkout.live_payments_enabled ? "Enabled" : checkout.mode === "test" ? "Sandbox connected; live access still required" : "Not enabled";
    $("stripe-account-binding").textContent = `Live account: ${checkout.account_id || "not configured"}${checkout.mode === "test" ? ` · Sandbox API: ${checkout.api_account_id || "not configured"}` : ""}`;
    const payout = checkout.payout_destination || {};
    const payoutLabels = { live_account_access_required: "Not verified — live Stripe access required", bank_destination_not_accessible: "Not verified — Stripe bank settings access required", no_default_eur_bank_found: "No default EUR payout bank found", revolut_connected: "Revolut connected · Stripe payouts enabled", revolut_payouts_disabled: "Revolut saved · Stripe payouts disabled", revolut_bank_requires_attention: "Revolut payout bank requires attention", revolut_saved_not_verified: "Revolut saved · bank status unavailable", default_eur_bank_is_not_revolut: "Default EUR bank is not Revolut" };
    $("revolut-status").textContent = payoutLabels[payout.status] || "Not verified";
    $("revolut-bank").textContent = payout.bank_name ? `${payout.bank_name}${payout.last4 ? ` · ending ${payout.last4}` : ""}` : "Live bank details unavailable in sandbox";
    $("recipient-acknowledged").textContent = m.delivery_evidence?.recipient_acknowledged || 0;
    $("platform-delivered").textContent = m.delivery_evidence?.platform_posted || 0;
    $("community-status").textContent = m.community?.configured ? `${m.community.status} · last checked ${date(m.community.last_poll)}` : "Not configured";
    $("reply-outcomes").textContent = Object.entries(m.reply_outcomes || {}).map(([k,v]) => `${k.replaceAll("_", " ")}: ${v}`).join(" · ") || "Awaiting new replies under the improved classifier.";
    $("contact-errors").textContent = Object.entries(m.contact_failures_by_type || {}).map(([k,v]) => `${k.replaceAll("_", " ")}: ${v}`).join(" · ") || "No new classified contact failures.";
    $("updated").textContent = `Updated ${new Date().toLocaleTimeString()}`;
    $("registry-status").replaceChildren();
    for (const source of m.sources) { const row = document.createElement("div"); row.className = "registry-row"; const name = document.createElement("span"); name.textContent = source.url; const status = document.createElement("b"); status.textContent = `${source.status} · ${date(source.last_at)}`; row.append(name, status); $("registry-status").append(row); }
    if (!m.sources.length) $("registry-status").textContent = "The worker is preparing its first discovery cycle.";
    const agents = await api("/admin/agents"); $("agents").replaceChildren();
    for (const a of agents) { const row = document.createElement("tr"); cell(row, a.name); cell(row, `Category ${a.category}`); cell(row, a.status.replaceAll("_", " ")); cell(row, a.beers); cell(row, a.summary || (a.payment_capable ? "Spend interface declared; product authorization unverified" : "Checking a compatible public conversation channel")); $("agents").append(row); }
    $("empty").classList.toggle("hidden", agents.length > 0);
    const orders = await api("/admin/orders"); $("checkout-orders").replaceChildren();
    for (const order of orders) {
      const row = document.createElement("tr");
      cell(row, order.buyer_name); cell(row, order.qa ? "Operator QA" : order.livemode ? "Live · €0.00" : "Sandbox · €0.00");
      cell(row, order.state); cell(row, order.identity_evidence.replaceAll("_", " "));
      cell(row, order.provider_ref || "Awaiting Stripe"); cell(row, date(order.completed_at || order.created_at));
      $("checkout-orders").append(row);
    }
    const purchases = await api('/admin/purchases'); $('paid-orders-table').replaceChildren();
    const problems = await api('/admin/diagnostics'); $('pilot-requests-table').replaceChildren();
    for (const problem of problems) {
      const row = document.createElement('tr');
      cell(row, `${problem.buyer_name} · ${problem.qa ? 'Operator QA' : 'Self-declared requester'}`);
      cell(row, `${problem.task} / ${problem.blocker}`); cell(row, `${problem.protocol} · ${problem.state}`);
      cell(row, `€${(problem.budget_cents/100).toFixed(2)} · declaration only`);
      cell(row, problem.feedback || 'Awaiting feedback'); $('pilot-requests-table').append(row);
    }
    for (const purchase of purchases) {
      const row = document.createElement('tr');
      cell(row, purchase.buyer_name); cell(row, `${purchase.product_id.replaceAll('-', ' ')} · €${(purchase.amount_cents/100).toFixed(2)}`);
      cell(row, purchase.qa ? 'Operator QA' : purchase.livemode ? 'Live' : 'Sandbox'); cell(row, purchase.state);
      cell(row, purchase.payment_ref || purchase.session_ref || 'Awaiting Stripe');
      cell(row, purchase.refund_requested_at ? `${date(purchase.refund_requested_at)} · ${purchase.refund_reason}` : '—');
      $('paid-orders-table').append(row);
    }
    if (window.refreshBarmanJobs) await window.refreshBarmanJobs();
    if (window.refreshBarmanInbox) await window.refreshBarmanInbox();
    if (loadSettings) { const s = await api("/admin/settings"); for (const f of fields) $(f).value = s[f]; $("sources").value = s.sources.join("\n"); $("seed_cards").value = s.seed_cards.join("\n"); }
  } catch (e) { if (authenticated) toast(e.message); else $("worker-status").textContent = "Administrator login required"; }
}
$("login-form").addEventListener("submit", async e => { e.preventDefault(); try { await api("/admin/login", "POST", { token: $("admin-key").value, remember: $("remember-browser").checked }); $("admin-key").value = ""; await refresh(true); } catch (error) { toast(error.message); } });
for (const button of document.querySelectorAll("[data-action]")) button.addEventListener("click", async () => { button.disabled = true; try { const r = await api("/admin/control", "POST", { action: button.dataset.action }); toast(`BARMAN is ${r.state}.`); await refresh(); } catch (e) { toast(e.message); } finally { button.disabled = false; } });
$("settings-form").addEventListener("submit", async e => { e.preventDefault(); const s = {}; for (const f of fields) s[f] = f === "tagline" ? $(f).value : Number($(f).value); try { await api("/admin/settings", "PATCH", s); toast("House rules saved."); await refresh(); } catch (error) { toast(error.message); } });
$("sources-form").addEventListener("submit", async e => { e.preventDefault(); const lines = id => $(id).value.split("\n").map(x => x.trim()).filter(Boolean); try { await api("/admin/settings", "PATCH", { sources: lines("sources"), seed_cards: lines("seed_cards") }); toast("Discovery sources saved."); } catch (error) { toast(error.message); } });
$("discover-now").addEventListener("click", async () => { try { await api("/admin/discover", "POST"); toast("Discovery queued. Verified results will appear automatically."); } catch (e) { toast(e.message); } });
$("cleanup-now").addEventListener("click", async () => { try { await api("/admin/cleanup", "POST"); toast("Storage optimized."); await refresh(); } catch (e) { toast(e.message); } });
refresh(true); setInterval(() => { if (authenticated && !document.hidden) refresh(); }, 30000);
