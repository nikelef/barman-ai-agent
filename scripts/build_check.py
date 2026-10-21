"""Render build-stage check on a dedicated validation branch, never production fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys

url = os.environ.get("BARMAN_VALIDATION_DATABASE_URL")
if url:
    path = Path("/tmp/barman-build-db.json")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"DATABASE_URL": url}, f)
        result = subprocess.run([sys.executable, "-m", "scripts.cloud_smoke", str(path)])
        raise SystemExit(result.returncode)
    finally:
        path.unlink(missing_ok=True)
else:
    print("No cloud validation branch configured; run local test suite before deployment.")

