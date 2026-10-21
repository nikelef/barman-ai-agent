"""Submit only BARMAN's own public card to the documented public registry ingest."""
import json
import sys
import httpx

card = sys.argv[1]
if not card.startswith("https://barman-ai-agent.onrender.com/"):
    raise ValueError("Only this deployment's own card is authorized")
with httpx.Client(timeout=45, trust_env=False, follow_redirects=False) as client:
    response = client.post("https://api.a2a-registry.org/public/ingest", json={"manifestUrl": card},
        headers={"User-Agent": "BARMAN/1.0 (public Agent Card registration)"})
    try:
        result = response.json()
    except ValueError:
        result = {"format": "non-json"}
    print(json.dumps({"registry_status": response.status_code, "response": result}))

