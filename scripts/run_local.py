"""Local launch with optional cloud DB; environment secrets never appear in argv."""
import json
import os
from pathlib import Path
import runpy

root = Path(__file__).resolve().parents[1]
os.chdir(root)
env_file = root / ".local" / "cloud-env.json"
if env_file.exists():
    for key, value in json.loads(env_file.read_text()).items():
        os.environ[key] = value
os.environ.setdefault("BARMAN_DATA_DIR", str(root / "data"))
os.environ.setdefault("BARMAN_HOST", "127.0.0.1")
os.environ["BARMAN_PUBLIC_URL"] = "http://127.0.0.1:8787"
if os.getenv("BARMAN_CLOUD_URL"):
    runpy.run_path(str(root / "scripts" / "cloud_schedule.py"), run_name="__main__")
else:
    runpy.run_module("barman", run_name="__main__")

