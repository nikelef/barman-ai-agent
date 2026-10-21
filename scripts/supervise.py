"""Detached watchdog. Rotates process output and restarts unexpected child exits."""
from logging.handlers import RotatingFileHandler
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

root = Path(__file__).resolve().parents[1]
os.chdir(root)
data = root / "data"
data.mkdir(exist_ok=True)
log = logging.getLogger("barman-supervisor")
log.setLevel(logging.INFO)
handler = RotatingFileHandler(data / "supervisor.log", maxBytes=65536, backupCount=1, encoding="utf-8")
handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
log.addHandler(handler)
stop_file = data / "service.stop"
(data / "supervisor.pid").write_text(str(os.getpid()))
child = None


def shutdown(*_):
    if child and child.poll() is None:
        child.terminate()
    raise SystemExit(0)


signal.signal(signal.SIGTERM, shutdown)
signal.signal(signal.SIGINT, shutdown)
try:
    while not stop_file.exists():
        child = subprocess.Popen([sys.executable, str(root / "scripts" / "run_local.py")], cwd=root,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log.info("Started BARMAN pid=%s", child.pid)
        (data / "app.pid").write_text(str(child.pid))
        for line in child.stdout:
            # Do not log exception payloads or network requests. Keep lifecycle lines only.
            if any(x in line for x in ("Uvicorn running", "Application startup complete", "Application shutdown complete", "Started server process")):
                log.info(line.strip()[:200])
        code = child.wait()
        if code == 0:
            break
        log.warning("BARMAN exited with code %s; restart in 15 seconds", code)
        time.sleep(15)
finally:
    if child and child.poll() is None:
        child.terminate()
    (data / "supervisor.pid").unlink(missing_ok=True)

