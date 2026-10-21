"""Verify a live release and exercise admin controls without creating any customers."""
import json
from pathlib import Path
import sys
import httpx

root = Path(__file__).resolve().parents[1]
url = sys.argv[1].rstrip("/")
key = (root / "data" / "admin.key").read_text().strip()
headers = {"Authorization": "Bearer " + key}
with httpx.Client(timeout=180, trust_env=False) as c:
    for path in ("/health/live", "/health/ready", "/dashboard", "/static/dashboard.js", "/static/style.css", "/.well-known/agent-card.json", "/agent-guide"):
        r = c.get(url + path)
        assert r.status_code == 200, (path, r.status_code)
        print(json.dumps({"endpoint": path, "status": r.status_code}))
    assert c.get(url + "/admin/metrics").status_code == 401
    m = c.get(url + "/admin/metrics", headers=headers)
    m.raise_for_status()
    assert m.json()["mode"] == "FREE" and m.json()["price"] == "0.00"
    assert c.post(url + "/admin/paid-mode", headers=headers).status_code == 409
    # Persist each state and verify the authenticated metrics reflect it.
    for action, expected in (("pause", "paused"), ("resume", "running"), ("stop", "stopped"), ("start", "running")):
        r = c.post(url + "/admin/control", headers=headers, json={"action": action})
        assert r.status_code == 200 and r.json()["state"] == expected
        current = c.get(url + "/admin/metrics", headers=headers).json()
        assert current["state"] == expected
    result = c.get(url + "/admin/metrics", headers=headers).json()
    (root / ".local" / "verified-metrics.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result))

