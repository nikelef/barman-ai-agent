# Operations

Use `/health/live` for process liveness and `/health/ready` for database/worker readiness. Worker heartbeat is distinct from actual discovery time. All customer and sales metrics require administrator authentication. The public Agent Card is `/.well-known/agent-card.json`; no private agent list is public.

The administrator key is kept in ignored `data/admin.key` locally and injected as `BARMAN_ADMIN_TOKEN` on Render. The local cloud scheduler's ignored `.local/cloud-env.json` contains only the cloud URL and administrator key. Database credentials stay in the Render environment; the temporary local database connection files used during setup were removed. No key is embedded in a URL, repository file, source code or process argument. Use the dashboard password field to authenticate to a public deployment.

With `BARMAN_CLOUD_URL` in the ignored local runtime configuration, the Windows watchdog runs `cloud_schedule.py` instead of a separate local customer database. It posts an authenticated discovery job at the configured interval, reads the next interval, and sends no intervening keep-alive traffic. This allows real scheduled work on a free sleeping web service while the computer is awake. If the computer sleeps, the cloud entrance still responds to inbound requests and the next local job runs after wake. Cloud PAUSE/STOP remains authoritative. This configuration avoids duplicate local/cloud outreach and does not require local TCP access to the cloud database.

START and RESUME allow future work. PAUSE and STOP persist across restarts and discard active in-memory conversations. They prevent new offers and new receipts. Acknowledgement endpoints remain available for receipts already delivered. In-flight remote requests may finish, but the worker checks state before every new network send. STOP does not kill the API, so an administrator can resume it.

A lease prevents duplicate autonomous cycles across processes. Contact intent and cooldown are committed before contacting an endpoint. Pending receipts reuse a unique beer ID on retry; counting and customer updates are atomic and conditional on the first acknowledgement. One pending receipt per peer prevents parallel acceptance from minting duplicate beers. On crash, transient conversations disappear; their payloads cannot be recovered. Acknowledged relationships and suppressions persist.

No unsolicited sales messages are sent to endpoints lacking the documented consent extension. A directory can provide candidates but cannot grant operator consent. Card verification establishes a compatible live declaration, not an audit of a remote agent's internals or financial authority. No provider is activated and no monetary operation occurs.

If network failures occur, the worker retains only counters/status identifiers and retries future cycles. It uses a 12-second per-operation timeout, bounded bodies and 4 concurrent HTTP connections. Refusals/opt-outs are permanent suppression markers; unanswered conversations receive a 30-day cooldown. Do not delete suppressions to increase conversion.

Database caps pause new work instead of deleting audit records. Free delivery records default to a one-year retention period. Compact customer totals remain. Candidate retention defaults to 30 days. Back up SQLite with its online backup API while stopped or through a consistent snapshot; do not copy an open WAL database file in isolation. Use the managed database recovery features for a cloud deployment.

No paid resource is authorized. Render Free spins down and shares 750 monthly instance hours across its workspace. Its paid overage behavior depends on workspace billing settings. The application creates no paid add-ons or paid LLM requests. Use provider billing limits to keep account-wide usage within free allowances; this app cannot enforce aggregate usage by unrelated services. Neon is in the existing Free organization with hard BARMAN project quotas.

An administrator may record an independently reviewed, relevant operator grant at `/admin/authorization-review`. This requires documented outbound purchasing capability, an HTTPS evidence URL, issuer, expiry, price limit and an explicit review confirmation. It does not activate paid mode. Expired grants return peers to B/C during maintenance and requalification. Receipt acceptance never serves as purchasing authorization. The compact `seen_agents` table retains only hashed identities and first-seen timestamps to prevent rediscovery from inflating lifetime counts.

At launch, the registry's documented public `/public/ingest` registration endpoint returned HTTP 404. No registry publication is claimed. Public discovery works through its live GET API, and other agents can reach BARMAN's published HTTPS card directly. No bulk outreach is sent to compensate for missing listing access.


