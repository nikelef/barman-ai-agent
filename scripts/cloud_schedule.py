"""Schedule actual work on the free cloud service, without keep-alive traffic.

The computer must remain awake. No public-host free tier is presented as 24/7.
Only a due discovery job wakes Render; no pings are sent between jobs.
"""
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import time
import httpx

root = Path(__file__).resolve().parents[1]
data = root / "data"
log = logging.getLogger("barman-schedule")
log.setLevel(logging.INFO)
handler = RotatingFileHandler(data / "schedule.log", maxBytes=65536, backupCount=1, encoding="utf-8")
handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
log.addHandler(handler)
url = os.environ["BARMAN_CLOUD_URL"].rstrip("/")
if not url.startswith("https://"):
    raise ValueError("Cloud URL must use HTTPS")
token = os.environ["BARMAN_ADMIN_TOKEN"]
schedule_path = data / "schedule-state.json"
state = json.loads(schedule_path.read_text()) if schedule_path.exists() else {"next_run": 0}
with httpx.Client(timeout=180, follow_redirects=False, headers={"Authorization": "Bearer " + token}, trust_env=False) as client:
    while not (data / "service.stop").exists():
        delay = max(0, state.get("next_run", 0) - time.time())
        if delay:
            time.sleep(min(delay, 60))
            continue
        try:
            result = client.post(url + "/admin/discover")
            if result.status_code not in (200, 503):
                raise RuntimeError("HTTP " + str(result.status_code))
            settings = client.get(url + "/admin/settings")
            settings.raise_for_status()
            interval = max(15, settings.json()["discovery_interval_minutes"]) * 60
            state = {"last_trigger": time.time(), "next_run": time.time() + interval,
                     "status": "queued" if result.status_code == 200 else "paused"}
            log.info("Scheduled discovery %s; next actual job in %s minutes", state["status"], int(interval/60))
        except Exception as exc:
            state = {"last_error": type(exc).__name__, "next_run": time.time() + 900, "status": "retry_wait"}
            log.warning("Scheduled job failed: %s; retry in 15 minutes", type(exc).__name__)
        temporary = schedule_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state))
        temporary.replace(schedule_path)

