"""Read-only live evidence. Never sends advertisements or creates fixture customers."""
import asyncio
import json
from barman.config import Config
from barman.network import SafeHTTP, NetworkError


async def main():
    http = SafeHTTP(Config())
    try:
        for url in ("https://api.a2a-registry.org/public/agents?payment_direction=outbound",
                    "https://api.a2a-registry.org/public/agents",
                    "https://www.a2a-registry.org/.well-known/agent-card.json"):
            try:
                allowed = await http.robots_allowed(url)
                data = await http.json(url) if allowed else {}
                print(json.dumps({"url": url, "robots_allowed": allowed,
                    "entries": len(data.get("agents", [])), "name": data.get("name"),
                    "sample": [{k: a.get(k) for k in ("displayName", "manifestUrl", "payment")} for a in data.get("agents", [])[:3]]}))
            except NetworkError as exc:
                print(json.dumps({"url": url, "error": str(exc)}))
    finally:
        await http.close()


if __name__ == "__main__":
    asyncio.run(main())

