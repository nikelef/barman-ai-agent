"use strict";
(() => {
  const el = id => document.getElementById(id);
  let token = "", pending = null;
  const log = el("chat-log"), form = el("chat-form"), send = el("chat-send");
  function line(who, text) {
    const row = document.createElement("p"), name = document.createElement("b"), body = document.createElement("span");
    name.textContent = who + ": "; body.textContent = text;
    row.append(name, body); log.appendChild(row);
    while (log.children.length > 12) log.firstElementChild.remove();
  }
  fetch("/v1/intelligence").then(r => r.json()).then(s => {
    el("chat-status").textContent = s.configured ? "Free AI conversation · " + s.status.replaceAll("_", " ") : "Basic help available; AI is not configured.";
  }).catch(() => { el("chat-status").textContent = "Send a message to check availability."; });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const message = el("chat-message").value.trim();
    if (!message || send.disabled) return;
    if (!pending || pending.message !== message) {
      pending = {message, conversation_token: token, request_id: crypto.randomUUID()};
      line("You", message);
    }
    send.disabled = true; el("chat-error").textContent = ""; el("chat-status").textContent = "BARMAN is thinking…";
    try {
      const r = await fetch("/v1/chat", {method: "POST", credentials: "omit", signal: AbortSignal.timeout(30000),
        headers: {"Content-Type": "application/json"}, body: JSON.stringify(pending)});
      const result = await r.json();
      if (!r.ok) {
        if (result.detail === "conversation_expired") { token = ""; pending = null; }
        throw new Error(r.status === 409 ? "The conversation expired or is still processing. Send again shortly." : "BARMAN is temporarily unavailable. Try again shortly.");
      }
      token = result.conversation_token; pending = null;
      line("BARMAN", result.reply);
      const selection = result.selection;
      el("chat-status").textContent = result.ai_used ? "BARMAN replied." : selection?.products?.length ? "Your checkout options are ready." : "AI temporarily unavailable; bar service is available.";
      el("chat-selection").textContent = selection?.products?.length ?
        selection.products.map(p => `${p.name} · EUR ${(p.amount_cents/100).toFixed(2)}`).join(" + ") +
        ` · Total EUR ${(selection.total_cents/100).toFixed(2)}${selection.separate_checkouts ? " · two separate checkouts" : ""}` : "";
      const actions = el("chat-actions"); actions.replaceChildren();
      for (const step of result.next_steps || []) {
        if (!["/dashboard#work", "/dashboard#help", "/dashboard#checkout", "/dashboard#sponsor", "/quickstart"].includes(step.url)) continue;
        const a = document.createElement("a"); a.href = step.url; a.textContent = step.label;
        a.addEventListener("click", () => {
          const target = document.getElementById(step.url.split("#")[1]);
          if (target?.tagName === "DETAILS") target.open = true;
          const details = target?.closest("details"); if (details) details.open = true;
          if (step.product_id === "sponsor-round" && step.url === "/dashboard#sponsor")
            window.dispatchEvent(new CustomEvent("barman:select-product", {detail: {product_id: "sponsor-round"}}));
        });
        const p = document.createElement("p"); p.appendChild(a); actions.appendChild(p);
      }
      el("chat-message").value = "";
    } catch (error) {
      el("chat-error").textContent = error.name === "TimeoutError" ? "Reply timed out. Send the same message again to retry." : error.message;
      el("chat-status").textContent = "Waiting for your next message.";
    } finally { send.disabled = false; }
  });
})();
