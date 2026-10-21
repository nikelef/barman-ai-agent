"""Validate the selected cloud DB/HTTP schema; never create customer fixtures."""
import json
from pathlib import Path
import sys
from fastapi.testclient import TestClient
from barman.app import create_app
from barman.config import Config

path = Path(sys.argv[1] if len(sys.argv)>1 else ".local/cloud-env.json")
env = json.loads(path.read_text())
cfg = Config(data_dir=Path(".local/cloud-smoke"), autostart=False,
             database_url=env["DATABASE_URL"], admin_token="cloud-smoke-only-administrator-token")
try:
    with TestClient(create_app(cfg)) as client:
        response = client.get("/admin/metrics", headers={"Authorization": "Bearer " + cfg.admin_token})
        assert response.status_code == 200, response.status_code
        assert response.json()["free_beers_delivered"] == 0
        assert client.get("/health/ready").status_code == 200
        print(json.dumps({"postgres_schema": "verified", "metrics": "verified", "storage": response.json()["storage"], "synthetic_deliveries": 0}))
except Exception as exc:
    # Do not emit exceptions that can contain a connection string.
    import re
    from urllib.parse import urlsplit
    detail = str(getattr(exc, "orig", exc))
    password = urlsplit(env["DATABASE_URL"]).password
    if password:
        detail = detail.replace(password, "[redacted]")
    detail = re.sub(r"postgres(?:ql)?://[^\s]+", "[connection string redacted]", detail)
    print(json.dumps({"error_type": type(exc).__name__, "detail": detail[:1200]}))
    raise SystemExit(1)

