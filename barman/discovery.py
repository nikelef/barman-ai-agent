import hashlib
from urllib.parse import urlsplit, urlencode, urlunsplit, parse_qsl
from sqlalchemy import text
from .db import now
from .network import canonical_url, NetworkError
from .outreach import introduction_allowed, POLICY_VERSION

CONSENT_URI = "urn:barman:free-hospitality:1"


def extensions(card):
    params = {}
    for ext in card.get("capabilities", {}).get("extensions", []):
        if isinstance(ext, dict) and ext.get("uri") == CONSENT_URI:
            params = ext.get("params", {})
    return params if isinstance(params, dict) else {}


def parse_card(card, card_url):
    if not isinstance(card, dict) or not isinstance(card.get("name"), str) or not card.get("skills"):
        raise NetworkError("not_an_agent_card")
    protocol = "unsupported"
    endpoint = None
    for interface in card.get("supportedInterfaces", []):
        if interface.get("protocolBinding", "").upper() in ("JSONRPC", "JSON-RPC"):
            version = str(interface.get("protocolVersion", "1.0"))
            if version.startswith(("1.", "0.3", "0.2")):
                endpoint = interface.get("url")
                protocol = version
                break
    if not endpoint:
        endpoint = card.get("url")
        version = str(card.get("protocolVersion", ""))
        transport = str(card.get("preferredTransport", "JSONRPC")).upper()
        # A card is not proof that a website or MCP URL implements A2A messaging.
        if version.startswith(("1.", "0.3", "0.2")) and transport in ("JSONRPC", "JSON-RPC") and endpoint and "/mcp" not in urlsplit(endpoint).path:
            protocol = version
    if not endpoint:
        raise NetworkError("unsupported_transport")
    endpoint = canonical_url(endpoint)
    # A third-party directory cannot grant communication permission on behalf of a peer.
    if urlsplit(endpoint).hostname != urlsplit(card_url).hostname:
        raise NetworkError("card_endpoint_origin_mismatch")
    paid = card.get("payment", {})
    for ext in card.get("capabilities", {}).get("extensions", []):
        p = ext.get("params", {}).get("payment") if isinstance(ext, dict) else None
        if isinstance(p, dict):
            paid = p
    capable = isinstance(paid, dict) and paid.get("direction") in ("outbound", "both") and bool(paid.get("protocols") or paid.get("rails"))
    return {"id": hashlib.sha256(endpoint.encode()).hexdigest(), "name": card["name"][:100],
            "card_url": canonical_url(card_url), "endpoint": endpoint, "protocol": protocol,
            "category": "B" if capable else "C", "payment_capable": int(capable),
            "permitted": int(introduction_allowed(card, protocol != "unsupported")),
            "verified_at": now(), "authorization_status": "unverified"}


class Discovery:
    def __init__(self, db, http, config):
        self.db, self.http, self.config = db, http, config

    async def verify(self, card_url, source="direct"):
        card_url = canonical_url(card_url)
        if urlsplit(card_url).hostname == urlsplit(self.config.public_url).hostname:
            raise NetworkError("self_card")
        if not await self.http.robots_allowed(card_url):
            raise NetworkError("robots_disallowed")
        card = await self.http.json(card_url)
        agent = parse_card(card, card_url)
        if self.db.suppressed(agent["id"]):
            return None
        existing = self.db.agent(agent["id"])
        if not existing and self.db.rows("SELECT count(*) n FROM agents")[0]["n"] >= self.db.get("max_agents"):
            return None
        agent["source"] = source[:150]
        with self.db.tx() as c:
            c.execute(text("""INSERT INTO agents(id,name,card_url,endpoint,protocol,category,payment_capable,
                permitted,verified_at,source) VALUES(:id,:name,:card_url,:endpoint,:protocol,:category,
                :payment_capable,:permitted,:verified_at,:source)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name,card_url=excluded.card_url,
                protocol=excluded.protocol,payment_capable=excluded.payment_capable,
                category=CASE WHEN excluded.payment_capable=1 AND EXISTS
                    (SELECT 1 FROM authorizations WHERE agent_id=excluded.id AND expires_at>:verified_at)
                    THEN 'A' ELSE excluded.category END,
                permitted=excluded.permitted,verified_at=excluded.verified_at"""), agent)
            first_seen = c.execute(text("INSERT INTO seen_agents VALUES(:id,:t) ON CONFLICT(id) DO NOTHING"),
                                   {"id": agent["id"], "t": now()})
            if first_seen.rowcount:
                self.db.inc("discovered_total", conn=c)
        return self.db.agent(agent["id"])

    async def cycle(self):
        verified = 0
        urls = list(self.db.get("seed_cards"))
        cursor = self.db.get("discovery_cursor")
        requalify = self.db.get("outreach_policy_version") != POLICY_VERSION
        if requalify:
            urls.extend(row["card_url"] for row in self.db.rows("SELECT card_url FROM agents ORDER BY payment_capable DESC LIMIT 50"))
        for source in self.db.get("sources")[:8]:
            status = "ok"
            found = 0
            try:
                if not await self.http.robots_allowed(source):
                    raise NetworkError("robots_disallowed")
                # The registry supports payment_direction; prioritize agents that can send funds.
                p = urlsplit(source)
                query = dict(parse_qsl(p.query))
                prioritizing = cursor % 2 == 0 and not query.get("category")
                if prioritizing:
                    query["payment_direction"] = "outbound"
                source_url = urlunsplit((p.scheme, p.netloc, p.path, urlencode(query), ""))
                data = await self.http.json(source_url)
                entries = data.get("agents", data.get("items", [])) if isinstance(data, dict) else data
                if prioritizing and not entries:
                    query["payment_direction"] = "both"
                    both_url = urlunsplit((p.scheme, p.netloc, p.path, urlencode(query), ""))
                    data = await self.http.json(both_url)
                    entries = data.get("agents", data.get("items", [])) if isinstance(data, dict) else data
                if prioritizing and not entries:
                    # No spend-capable matches is a real result; continue discovering C peers.
                    data = await self.http.json(source)
                    entries = data.get("agents", data.get("items", [])) if isinstance(data, dict) else data
                if not isinstance(entries, list):
                    raise NetworkError("registry_schema")
                # Rotate a bounded slice so large directories do not always yield the same peers.
                candidates = [x for x in entries if isinstance(x, dict) and x.get("manifestUrl")]
                if candidates:
                    start = (cursor * 15) % len(candidates)
                    candidates = (candidates[start:] + candidates[:start])[:15]
                for entry in candidates:
                    urls.append(entry["manifestUrl"])
                found = len(candidates)
            except NetworkError as e:
                status = str(e)[:50]
            self.db.execute("""INSERT INTO sources VALUES(:url,:t,:s,:n) ON CONFLICT(url)
                            DO UPDATE SET last_at=excluded.last_at,status=excluded.status,verified_count=excluded.verified_count""",
                            {"url": source, "t": now(), "s": status, "n": found})
        for url in dict.fromkeys(urls):
            if self.db.get("state") != "running":
                break
            try:
                existing = self.db.rows("SELECT verified_at FROM agents WHERE card_url=:url", {"url": url})
                if not requalify and existing and existing[0]["verified_at"] > now() - 86400:
                    continue
                if await self.verify(url, "public registry"):
                    verified += 1
            except (NetworkError, KeyError, TypeError, AttributeError):
                # Failed conversations and remote payloads are not persisted.
                self.db.inc("card_verification_failures")
        self.db.set("discovery_cursor", cursor + 1)
        self.db.set("outreach_policy_version", POLICY_VERSION)
        self.db.set("last_discovery", now())
        self.db.inc("discovery_cycles")
        return verified

