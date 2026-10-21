"""Resolve only BARMAN runtime distributions; avoid unrelated global packages."""
from importlib.metadata import distribution
from packaging.requirements import Requirement
from pathlib import Path

todo = ["fastapi", "uvicorn", "httpx", "sqlalchemy", "psycopg", "psycopg-binary"]
seen = {}
while todo:
    name = todo.pop().lower().replace("_", "-")
    if name in seen:
        continue
    dist = distribution(name)
    seen[name] = dist.version
    for req in dist.requires or []:
        r = Requirement(req)
        if not r.marker or r.marker.evaluate({"extra": ""}):
            todo.append(r.name)
lines = ["# Runtime lock generated from verified installed distributions."]
for name, version in sorted(seen.items()):
    suffix = '; sys_platform == "win32"' if name == "colorama" else ""
    lines.append(f"{name}=={version}{suffix}")
Path("requirements.txt").write_text("\n".join(lines) + "\n")
print("Pinned", len(seen), "runtime distributions")

