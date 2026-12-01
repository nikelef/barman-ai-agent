export async function runScheduledDiscovery(pool, config, invoke = fetch, clock = () => Date.now()/1000) {
  const timestamp = clock();
  const set = (key, value) => pool.query("INSERT INTO settings(key,value) VALUES($1,$2) ON CONFLICT(key) DO UPDATE SET value=excluded.value", [key, JSON.stringify(value)]);
  const rows = await pool.query("SELECT key,value FROM settings WHERE key IN ('state','last_discovery','discovery_interval_minutes','inbox_enabled','jobs_enabled')");
  const settings = Object.fromEntries(rows.rows.map(row => [row.key, JSON.parse(row.value)]));
  await set("cloud_scheduler_provider", "neon-functions");
  await set("cloud_scheduler_last_check", timestamp);
  // Match the production Neon trigger's two-hour cadence.
  await set("cloud_scheduler_interval_minutes", 120);
  if (config.dryRun) return {status: "validation_only", pc_required: false};
  if (settings.state !== "running") {
    await set("cloud_scheduler_status", "paused");
    return {status: "paused", pc_required: false};
  }
  // Wake Render for enabled mail/job workers even when discovery isn't due.
  const hasPollingWorkers = settings.inbox_enabled === true || settings.jobs_enabled === true;
  await set("cloud_scheduler_mode", hasPollingWorkers ? "active_workers" : "discovery_when_due");
  if (!hasPollingWorkers && timestamp - Number(settings.last_discovery || 0) < Number(settings.discovery_interval_minutes || 360) * 60) {
    await set("cloud_scheduler_status", "waiting_until_due");
    return {status: "not_due", pc_required: false};
  }
  const holder = crypto.randomUUID();
  const claimed = await pool.query("INSERT INTO leases(name,holder,until_at) VALUES('cloud-scheduler',$1,$2) ON CONFLICT(name) DO UPDATE SET holder=excluded.holder,until_at=excluded.until_at WHERE leases.until_at<$3 RETURNING name", [holder, timestamp+180, timestamp]);
  if (!claimed.rowCount) return {status: "already_claimed", pc_required: false};
  try {
    // Waking a due service starts its own persistent worker. No admin key leaves Render.
    const url = new URL("/health/ready", config.baseUrl);
    if (url.protocol !== "https:") throw new Error("HTTPS required");
    const response = await invoke(url, {method: "GET", redirect: "manual", signal: AbortSignal.timeout(150000)});
    if (!response.ok) throw new Error(`upstream_${response.status}`);
    const body = await response.json();
    if (body.status !== "ok") throw new Error("worker_not_ready");
    const status = "worker_awake";
    await set("cloud_scheduler_status", status);
    await set("cloud_scheduler_last_run", clock());
    return {status, pc_required: false};
  } catch (error) {
    await set("cloud_scheduler_status", "retry_next_tick");
    // No response bodies, bearer keys or connection strings enter logs.
    throw new Error("cloud_discovery_trigger_failed");
  } finally {
    await pool.query("DELETE FROM leases WHERE name='cloud-scheduler' AND holder=$1", [holder]);
  }
}
