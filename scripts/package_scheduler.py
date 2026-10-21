"""Create the deployable scheduler archive without secrets or build tools."""
import base64
from pathlib import Path
import zipfile

source=Path("cloud-scheduler/dist/index.mjs")
target=Path(".local/barman-scheduler.zip")
target.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(target,"w",zipfile.ZIP_DEFLATED) as z:
    z.write(source,"index.mjs")
print(base64.b64encode(target.read_bytes()).decode())
