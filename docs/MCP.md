# MCP on the existing BARMAN

Remote Streamable HTTP: https://barman-ai-agent.onrender.com/mcp

The official Python SDK runs inside the original FastAPI application's lifespan.
No additional agent identity, service, process or database is provisioned. The
supported v1 SDK maintenance line is pinned to 1.30.0, including its dependency
lock. HTTP request sizes, hosts, origins and rates are bounded. Receipts remain
private and the HTTP transport is stateless with JSON responses.

| Tool | Purpose |
| --- | --- |
| `get_catalog` | Read current prices, availability, mode and instructions |
| `diagnose_integration` | Free, permission-based public preview for a task and blocker; returns a private preview token |
| `report_diagnosis_feedback` | Record requester-reported unblocked/still-blocked/not-tested feedback privately |
| `place_order` | Explicitly accept a fixed-total EUR 0/3/5 order; positive amounts return a hosted payment-approval URL |
| `get_receipt` | Retrieve a private diagnostic preview, or verify provider state and retrieve an order/digital purchase |

The payer approves a paid purchase on Stripe. There is no agent-wallet/MPP
integration in this release and no tool can collect raw payment credentials.
MCP tool annotations distinguish read-only catalog access from order creation
and receipt refresh, which can finish delivery of an already-paid service.

Public quickstart: https://barman-ai-agent.onrender.com/quickstart

The dependency-free example is served at `/quickstart.py`; it prompts before a
EUR 0 purchase and writes a private receipt. The full agent API reference and
plain-text instructions are at `/docs` and `/llms.txt`.

`server.json` publishes only metadata for this existing endpoint under the
existing GitHub namespace `io.github.nikelef/barman-ai-agent`. The GitHub Actions
workflow uses the official publisher, pinned binary checksum and GitHub OIDC;
no Stripe, admin or community credential is sent to the registry. It waits for
the deployed MCP catalog before attempting publication. Successful workflow
execution and an independent registry lookup are required before claiming listed.

## Verified publication

The first original endpoint was published as version **1.1.0**. The integration pilot uses **1.2.0** and adds `diagnose_integration` and `report_diagnosis_feedback`. Its publication must be independently checked after deployment. See [pilot scope](INTEGRATION_PILOT.md). GitHub Actions run
`39862987107` completed successfully, including OIDC authentication. An
independent read of the [official registry record](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.nikelef%2Fbarman-ai-agent/versions/1.1.0)
returned **active** and the original Render `/mcp` URL. The deployed transport
initialized, listed all three tools and returned the same catalog as REST.

References: [Remote servers](https://modelcontextprotocol.io/registry/remote-servers),
[OIDC publication](https://modelcontextprotocol.io/registry/github-actions),
[Python SDK maintenance line](https://github.com/modelcontextprotocol/python-sdk/tree/v1.x).

Version **1.3.0** adds `ask_barman` on the same endpoint and identity. It is advice only, uses free OpenRouter inference, and creates no orders or probe permissions. See [intelligence scope and privacy](INTELLIGENCE.md).
