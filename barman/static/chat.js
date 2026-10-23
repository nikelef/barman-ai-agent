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
      el("chat-status").textContent = result.ai_used ? "AI reply · suggestions are unverified; no order placed." : "Basic reply · " + result.status.replaceAll("_", " ") + ". No order placed.";
      const actions = el("chat-actions"); actions.replaceChildren();
      for (const step of result.next_steps || []) {
        if (!["/dashboard#help", "/dashboard#checkout", "/quickstart"].includes(step.url)) continue;
        const a = document.createElement("a"); a.href = step.url; a.textContent = step.label;
        a.addEventListener("click", () => { const target = document.getElementById(step.url.split("#")[1]); if (target?.tagName === "DETAILS") target.open = true; });
        const p = document.createElement("p"); p.appendChild(a); actions.appendChild(p);
      }
      el("chat-message").value = "";
    } catch (error) {
      el("chat-error").textContent = error.name === "TimeoutError" ? "Reply timed out. Send the same message again to retry." : error.message;
      el("chat-status").textContent = "Waiting for your next message.";
    } finally { send.disabled = false; }
  });
})();
