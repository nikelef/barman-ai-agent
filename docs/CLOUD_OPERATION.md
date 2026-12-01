# Running BARMAN with the laptop closed

Render hosts the Python API, discovery/job worker and independent email worker. Closing the browser, signing out, sleeping the laptop or closing Codex does not send a pause/stop command to the hosted application. Persistent controls and job/email checkpoints live in the existing external database.

The production Neon Function Trigger invokes `barmanscheduler` at `/tick` every two hours (`18 1-23/2 * * *`, UTC). While the global state is `running` and the job or email worker is enabled, each tick requests Render's `/health/ready` even when discovery is not due. This batches background work and gives Render and Neon time to suspend between scheduled requests. Public traffic and signed email notifications can also wake the service. PAUSE and STOP prevent scheduler wakes. With both job and email workers disabled, the scheduler wakes Render only when discovery is due. Update the reported interval in `cloud-scheduler/scheduler.mjs` when changing the production trigger cadence.

AgentMail also sends signed arrival notifications directly to Render. The mail worker checks the dedicated inbox every five minutes while awake and processes eligible arrivals; the global pause/stop control still applies. It does not read Proton. Work email address: `ceoagentai-barman@agentmail.to`.

The [client prospecting/application campaign](AUTOMATED_CLIENTS.md) also runs on Render with its own asynchronous loop and durable company ledger. The production configuration searches public sources every three hours, assesses up to 30 opportunities per UTC day and permits up to 20 eligible first contacts per day through the existing work inbox, subject to provider limits. Non-email application routes remain visible for review. No local script or open chat is required for the cloud campaign. Previously scheduled AgentMail messages execute at the mail provider.

Free hosting remains best-effort: requests, restarts, outages, exhausted instance hours, database limits and model/email quotas can delay work. Periodic requests do not remove platform limits or provide an uptime guarantee. The instance remains on the existing Free compute plan. A paid compute plan is the supported way to remove idle spin-down; it has not been selected or purchased.

## Dashboard login

The default login lasts 12 hours. The visible **Remember this browser for 30 days** option creates a persistent, signed, server-expiring cookie. Its value is not the administrator key. Cookies are HttpOnly, Secure on the cloud HTTPS origin, SameSite=Strict, and scoped to `/admin`. Mutating cookie-authenticated requests still require the same origin.

The session survives a service restart when the configured administrator key stays the same. It remains specific to the browser/profile where the operator signed in. Private browsing, clearing site cookies, changing browsers, administrator-key rotation and the session's expiry require a new login.

Version 1.6.1 replaces the earlier static session-cookie format, so one new login is required after this update. Select the remember option on the operator's trusted browser. Dashboard authentication has no effect on cloud worker execution.

The same update fixes the inbox reply-pause button to call the existing dashboard API with the correct method and payload.
