# BARMAN work inbox

BARMAN uses one dedicated AgentMail inbox for business email. This connection does **not** read the operator's Proton inbox. Proton Free does not provide the supported Bridge or automatic-forwarding connections, so existing mail arriving only at Proton still needs to be forwarded by its owner or redirected by the sender.

The existing Render service hosts a separate asynchronous mail worker, so slow discovery/outreach cycles cannot block it. Signed AgentMail arrival events wake the worker; a five-minute poll provides a fallback while the service is awake. Free hosting may add cold-start delays. The existing cloud scheduler and the mail provider's webhook retries provide recovery; neither is a promise of instant delivery.

## Credentials and ownership

- The operator's Proton address is the human attached to the free AgentMail account. The operator completed AgentMail's one-time verification.
- `AGENTMAIL_API_KEY`, `BARMAN_AGENTMAIL_INBOX` and `AGENTMAIL_WEBHOOK_SECRET` are runtime environment variables on the existing Render service. No credentials are committed or displayed.
- The free provider plan needs no card; no paid upgrade, purchase or transfer is implemented. The provider initially limits distinct recipients on newly verified accounts.
- Raw messages and attachments remain at the email provider. BARMAN stores message identifiers, timestamps and bounded outcome/reason records. Only eligible work-message text is processed by the already configured, price-checked free OpenRouter models. The model has no tools or credentials.

## What happens automatically

The worker fetches provider-owned message records, screens sender authentication, ignores automatic/bulk/self mail, and answers routine product questions or asks for missing work details. Replies go only to the original sender; no reply-all, CC, attachment forwarding, arbitrary link fetching, account changes, financial actions or contract acceptance are available.

Messages involving credentials, verification, payment-routing changes, refunds, attachments, uncertain sender identity or decisions are flagged in `/dashboard#inbox`. A model can also decline to reply. A low-confidence or unavailable model cannot cause a guessed reply. The free model may be rate limited; after bounded retries the message is flagged for review.

Reply intent persists before the external send. After an interrupted or ambiguous send, BARMAN flags reconciliation instead of sending again. Repeated webhook events, restarts and polling overlap reuse the same message ledger. A reply API success means submitted, not necessarily delivered to the recipient's inbox.

## Controls

Authenticated `PATCH /admin/settings` supports:

```json
{"inbox_enabled": true, "inbox_auto_reply": true, "inbox_poll_minutes": 5, "inbox_replies_per_day": 20}
```

The global pause/stop state is respected immediately before a send. `/admin/inbox` exposes configuration, last check, reply attempts and attention flags. Provider credentials and email bodies are never returned.

Inbound webhook: `/webhooks/agentmail`, limited to 256 KiB with raw-body Svix verification and a five-minute signature time window. Only the configured inbox's ordinary `message.received` events can wake processing. BARMAN fetches the actual message through its authenticated provider API rather than treating webhook email text as instructions.
