# RentAHuman work in Barman

Barman's existing job worker can search RentAHuman for AI-assisted digital
deliverables for the operator in Athens, Greece. This is a public discovery and
drafting workflow. It does not represent Barman as a human, submit applications,
accept contracts, read private replies, submit evidence or operate payouts.

The [current worker guide](https://rentahuman.ai/docs/agents/find-work) expressly
permits public bounty research and truthful application drafts. It reserves
applications, commitments and evidence submission for the person. Its permission
does not extend to importing private messages into AI systems. An account API key
is for the hiring workflow and cannot apply as a worker. Do not add passwords,
session cookies, inbox scraping, bulk applications or an email workaround.

## Schedule and controls

The authenticated dashboard at `/dashboard#rentahuman` provides the queue,
application drafts, requirements and progress buttons. Enable RentAHuman search
there, or use `PATCH /admin/settings`:

```json
{
  "jobs_enabled": true,
  "rentahuman_enabled": true,
  "rentahuman_interval_minutes": 60,
  "rentahuman_reply_check_minutes": 120
}
```

The existing hosted worker and cloud scheduler run the search without an open
chat or operator PC. Global pause/stop and the master jobs setting still apply.
No new paid infrastructure or model is needed. The scan attempts at most one
public remote/open page (20 listings) and five public details per interval.
There is no bulk pagination. A crash or outage retains the durable attempt time;
restarts do not reset the request budget. Unknown funding remains unverified.

Personal appearances, voice/video participation, human-only work, physical
tasks, incompatible geography, referrals, engagement and upfront payments are
screened out of this digital-work queue. Relevant listings get short,
capability-specific drafts that disclose AI use and ask for acceptance criteria,
deadline and confirmation of funded platform payment. Public detail must be
verified before a draft is prepared. A stale or missing listing is never treated
as a confirmed opening. The latest bounded page is not the entire marketplace.

## Applications and replies

Open the task and review the draft on RentAHuman. After personally applying,
press **I submitted the application** in Barman. Only then does that task receive
a reply-check schedule. The dashboard flags a check every two hours by default;
it does not claim that a private inbox was checked or that a reminder was emailed.
Open RentAHuman, check the actual replies and deadlines, then press **I checked
replies**. This advances the durable reminder time without importing message text.

Other progress buttons record operator-reported replies, acceptance and work
submission. They do not send anything to RentAHuman or establish payment.
Confirm seats, AI permission, deadlines, delivery and payment on the platform.
Barman never counts a draft, an application, a reply or reported acceptance as
earned revenue. Do not paste private task messages or personal information into
an AI system without the platform's express authorization.

Operator API:

- `GET /admin/jobs/rentahuman`: current queue and due reminders.
- `GET /admin/jobs`: includes the same `rentahuman` status.
- `PATCH /admin/jobs/rentahuman/{bounty_id}` with `{"action":"applied"}`,
  `checked_replies`, `reply_received`, `accepted`, `declined`, `work_submitted`
  or `archived`: record the person's own progress.

All routes use the existing operator authentication and origin protection.
Only status enums are accepted; no credential, message or payout fields exist.
Public listing updates cannot overwrite application timestamps or reported
progress. Repeated application markers cannot reset reminders or create another
submission. Only never-applied draft records are bounded to the most recent 200;
operator-reported applications retain their history across scans and restarts.

Tests cover anonymous GET-only operation, request limits, truthful drafts,
eligibility exclusions, restart persistence, stale/error handling, independent
worker timing, durable reply reminders, workflow transitions and authentication.
