# Scheduled paid-work search

The hosted BARMAN worker performs recurring job discovery after the operator enables it. The existing Neon cloud scheduler wakes the Render service; the operator's computer and an open chat are not required.

## Current automation

- Read the public Frantic, uGig and SwarmMemo APIs every 60 minutes.
- When separately enabled, search RentAHuman's public remote listings hourly, prepare up to five truthful digital-work drafts per scan and track operator-reported applications with two-hour reply-check reminders. See [the RentAHuman workflow](RENTAHUMAN.md); applications and private reply checks remain with the person.
- Separate advertised funded openings, unverified budgets, unavailable/private tasks, upfront-payment offers, and credit-only work.
- Check the selected Frantic identity's existing claims every 15 minutes, including delivery deadlines, missing evidence and payout setup.
- Prepare at most two application drafts per UTC day using the existing provider-verified free OpenRouter models. Drafts are saved for review and are never represented as sent, hired or paid.
- Save the schedule and bounded results in the existing database so a restart does not reset the last scan or cause immediate repeated requests.
- Show the results and operator blockers at `/dashboard#jobs`; the detailed JSON endpoint is `/admin/jobs` and requires the existing operator login.

This release automates finding and screening work and tracking existing claims. It does not autonomously accept arbitrary third-party contracts, perform unsupported tasks, publish unreviewed applications, access the operator's private inbox, or invent vendor receipts. Buyer acceptance, required native client connections and receiving-wallet onboarding remain real requirements.

The separately enabled [cloud client campaign](AUTOMATED_CLIENTS.md) adds broader source discovery, conservative qualification, free-model tailoring and user-authorized first-contact email proposals. Its company ledger, source rechecks and sending limits are separate from these legacy marketplace drafts. It does not accept contracts or spend money.

## Configuration

Use the existing authenticated `PATCH /admin/settings` with:

```json
{
  "jobs_enabled": true,
  "jobs_interval_minutes": 60,
  "jobs_agent_kid": "<existing verified Frantic agent ID>"
}
```

The ID is public; no Frantic agent token or GitHub credential is sent to the cloud. Pause/stop applies to job discovery as well as the previous worker routine. Setting `jobs_enabled` to false disables the job routine. Updates wake the worker and queue the next scan, subject to the shared worker lease.

## Money and evidence

The job scanner has only anonymous GET access to three fixed, documented sources and the selected agent's public status endpoint. It has no funding, checkout, wallet-signing, paid search, transfer or purchase operation. Its spending limit is zero. Source requests and drafts do not establish income.

The dashboard labels Frantic's earnings as venue-reported. Confirmed Stripe customer receipts retain their existing separate accounting. A job listing, claim, report or third-party earnings counter must not be silently promoted into independently verified settled revenue.

On source failure the scanner retries at the next scheduled interval, retains previous entries as stale, keeps the last known claim state, and displays the failure. It never clears a missing receipt or labels an unavailable source as an empty successful search.

Verification covers restart persistence, hourly discovery versus 15-minute claim checks, pause and disabled states, source outages, credit-only rewards, funding/access exclusions, draft limits, operator authentication, invalid settings, and the shared worker wake-up path.
