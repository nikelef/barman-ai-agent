# Cloud client prospecting and applications

BARMAN's client campaign runs inside the existing Render application, independently of the laptop and this chat. The existing Neon trigger keeps the enabled job/mail service available. Prospecting has its own asynchronous worker and database lease, so bartender discovery does not have to finish before a campaign check.

## What runs automatically

- Rotate searches in the current Hacker News hiring thread, public GitHub bounty issues, Jobbi's multiple-board feed and original n8n buyer requests. Check two public programme/partner pages from the rotating seed list as well. The production campaign uses a three-hour interval after the 31 October review; a fresh installation remains disabled until configured.
- Treat index results as discovery. Check the original public invitation, contact details and current availability. Anonymous page requests respect robots rules and the existing public-DNS/TLS/response-size protections.
- Require a relevant paid contract/contribution or partnership invitation and an actual published application email. Reject known closed, expired, unsupported, deposit-dependent, human-only and AI-ineligible material. A model may decline additional cases.
- Use the existing provider-price-checked free models to assess fit and tailor a bounded first-contact service proposal. The model has no credentials, mail tools, spending authority or ability to choose an unobserved recipient or price.
- Production is configured for up to 20 first-contact attempts per UTC day, 30 free-model opportunity assessments per day and four assessments per scan. The existing free-provider allowance and backoff still apply. Failed/declined assessments count against both budgets; a run cannot silently use the whole daily budget just because no draft passed. There is no requirement to fill a quota when suitable opportunities are absent.
- Recheck the source, invitation and email immediately before a send. A changed or inaccessible invitation waits for review. Proposals disclose AI production and claim no human CV, client history, completed work, guaranteed outcomes or accepted deadline.
- Record the intended send before calling AgentMail. A timeout or interrupted send needs reconciliation; it cannot cause an automatic duplicate. A definitive provider rate-limit rejection is deferred until its reported reset, without an upgrade or alternate identity.

Public source docs: [HN search](https://hn.algolia.com/api), [GitHub issue search](https://docs.github.com/en/rest/search/search?apiVersion=2022-11-28#search-issues-and-pull-requests), [Jobbi feed](https://jobbi.org/llms.txt), [AgentMail limits](https://docs.agentmail.to/knowledge-base/agent-sign-up-limits).

## Persistent history and replies

One compact record per company domain stores the public invitation, verified application email, bounded excerpt, exact proposed message/hash and provider reference. A unique domain key prevents another first-contact proposal to another employee at the same company. Historical sent/scheduled applications must be imported before enabling the campaign; those records also reserve their scheduled contact day against the daily ceiling.

The existing hosted inbox handles routine questions. Replies from tracked companies are recorded as `reply_received`, not as a sale. Explicit refusals/opt-outs suppress new campaign contact. Selection, custom pricing, deadlines, invoices, account onboarding and contracts need review. The campaign does not sign agreements, buy tools, pay entry fees, take wallet actions, execute third-party code or automatically perform arbitrary client work.

Previously created AgentMail scheduled drafts remain provider-managed, with their original sending dates. Campaign controls govern new campaign work and do not silently cancel those earlier drafts.

## Dashboard and controls

Open `/dashboard#jobs` for source health, last/next scan, daily limit, provider wait time and the client/application pipeline. The new controls pause discovery or new applications separately and can request a scan without a laptop job. Global Pause/Stop and disabling job search also stop new campaign work.

The dashboard also shows why assessments did not produce proposals and retains a bounded seven-day list of relevant sources that need a form, GitHub or another submission route. Those are discovery records, not sent applications or confirmed funded work. A closed n8n reply thread does not alone close the job: the board's own guidelines direct applicants to the author's published email/form/DM. An explicitly withdrawn or expired invitation remains ineligible.

Authenticated status: `GET /admin/prospecting`. Authenticated historical import: `POST /admin/prospecting/import`. Request a cloud scan: `POST /admin/prospecting/scan`.

Configuration through the existing `PATCH /admin/settings`:

```json
{
  "jobs_enabled": true,
  "prospecting_enabled": true,
  "prospecting_send_enabled": true,
  "prospecting_interval_minutes": 180,
  "prospecting_daily_limit": 20,
  "prospecting_assessments_per_day": 30,
  "prospecting_assessments_per_scan": 4
}
```

The feature defaults off in a fresh installation. `prospecting_next_send_after` preserves a provider's wait time in the cloud database. Source failures retry on the next scheduled scan; ambiguous mail outcomes are never automatically retried. The 2,000-company cap and existing storage ceiling stop new intake before unbounded growth. No suppression or sent marker is silently removed.

## Evidence and limits

This is scheduled public-source prospecting, not an embedded copy of the interactive Exa plugin. It does not require an exported plugin credential or paid search subscription. Sources without a verifiable email/application route remain ineligible for automatic sending; a web form, CAPTCHA, mandatory human author, account requirement or unknown eligibility is not bypassed.

The service runs independently of the computer, subject to the existing free hosting, database, model and mail allowances and provider outages. Finding a prospect, preparing a proposal, submitting it, receiving a reply, agreeing work and receiving verified payment are distinct stages. No number of discovered pages or submitted applications guarantees a client or income.

On 31 October, the operator-authorized campaign also registered the disclosed BARMAN work profile on GitProduct and submitted a tailored contributor application with an [original three-provider comparison](https://gist.github.com/nikelef/8dcdc2a393c7863c126fa1f10b66b7fe). The listed USD 15 scope was unfunded, and the application explicitly requested funding and assignment before further work. The platform accepted the application and its exact note was read back; this is neither an assignment nor revenue. Marketplace registration does not itself make a new marketplace continuously operated by this service.
