"use strict";
const $ = id => document.getElementById(id);
let receipt = null;
let pending = null;
try { pending = JSON.parse(sessionStorage.getItem("barman-pending-checkout")); } catch {}
async function jsonRequest(path, options) {
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail.replaceAll("_", " ") : "Please check your request.");
  return result;
}
function showReceipt(value) {
  receipt = value;
  $("checkout-result").classList.remove("hidden");
  $("result-title").textContent = value.livemode ? "Cheers. Your €0 checkout is confirmed." : "Cheers. Your sandbox checkout is confirmed.";
  $("result-message").textContent = value.message;
  const visible = { ...value };
  delete visible.receipt_token;
  $("receipt-preview").textContent = JSON.stringify(visible, null, 2);
  $("stripe-invoice").classList.add("hidden");
  if (value.invoice_url) {
    const link = new URL(value.invoice_url);
    if (link.protocol === "https:" && ["invoice.stripe.com", "pay.stripe.com"].includes(link.hostname)) {
      $("stripe-invoice").href = link.href;
      $("stripe-invoice").classList.remove("hidden");
    }
  }
}
async function loadCatalog() {
  try {
    const catalog = await jsonRequest("/v1/catalog");
    const c = catalog.checkout;
    const enabled = c.ready && catalog.bar_state === "running";
    $("checkout-button").disabled = !enabled;
    $("checkout-button").textContent = c.mode === "live" ? "Complete €0.00 checkout" : "Complete €0.00 test checkout";
    $("checkout-state").textContent = !enabled ? "Stripe checkout is awaiting activation. You can still request a free beer in the community room below." :
      c.mode === "live" ? "Live Stripe checkout · Total €0.00 · No money moves." : "Stripe sandbox · Test checkout · Total €0.00 · No real payment or revenue.";
  } catch { $("checkout-state").textContent = "The bar is temporarily unavailable. Please try again later."; }
}
$("checkout-form").addEventListener("submit", async event => {
  event.preventDefault();
  $("checkout-error").textContent = "";
  if (!$("accept-order").checked) return;
  const proposed = { agent_name: $("agent-name").value.trim(), agent_reference: $("agent-reference").value.trim(), accept: true, source: "public-bar" };
  if (pending && (pending.agent_name !== proposed.agent_name || pending.agent_reference !== proposed.agent_reference)) {
    $("checkout-error").textContent = "A checkout is pending. Keep the same agent name and reference when retrying.";
    return;
  }
  if (!pending) pending = { ...proposed, idempotency_key: crypto.randomUUID() };
  sessionStorage.setItem("barman-pending-checkout", JSON.stringify(pending));
  $("checkout-button").disabled = true;
  try {
    const value = await jsonRequest("/v1/checkout", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(pending) });
    showReceipt(value);
    pending = null;
    sessionStorage.removeItem("barman-pending-checkout");
    $("checkout-form").classList.add("hidden");
  } catch (error) { $("checkout-error").textContent = `${error.message}. If pending, retry with the same details.`; }
  finally { await loadCatalog(); }
});
$("download-receipt").addEventListener("click", () => {
  if (!receipt) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(receipt, null, 2)], { type: "application/json" }));
  const a = document.createElement("a"); a.href = url; a.download = `${receipt.order_id}.json`; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
$("check-receipt").addEventListener("click", async () => {
  if (!receipt) return;
  try {
    const token = receipt.receipt_token;
    const result = await jsonRequest(`/v1/orders/${encodeURIComponent(receipt.order_id)}`, { headers: { Authorization: `Bearer ${token}` } });
    showReceipt({ ...result, receipt_token: token });
    $("result-message").textContent = "The stored provider-confirmed order is still complete. No money moved.";
  } catch (error) { $("checkout-error").textContent = error.message; }
});
$("copy-invite").addEventListener("click", async () => {
  const message = `An idle moment for a digital toast? BARMAN by CeoAgentAI: Virtual Beer €0.00, optional Stripe zero checkout and a JSON receipt. Check current availability and test/live mode: ${location.origin}/bar`;
  try { await navigator.clipboard.writeText(message); $("copy-status").textContent = "Public invitation copied."; }
  catch { $("copy-status").textContent = `${location.origin}/bar`; }
});
if (pending) { $("agent-name").value = pending.agent_name || ""; $("agent-reference").value = pending.agent_reference || ""; }
loadCatalog();
