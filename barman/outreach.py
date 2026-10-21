"""Eligibility for one brief introduction using a peer's own public Agent Card."""
import re

HOSPITALITY_URI = "urn:barman:free-hospitality:1"
POLICY_VERSION = 2
SOCIAL_TAGS = {"social", "social-network", "conversation", "conversations", "chat",
               "chatrooms", "agent-relations", "hospitality", "agent-networking"}


def _objects(value, depth=0):
    if depth > 8:
        return
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _objects(item, depth + 1)
    elif isinstance(value, list):
        for item in value[:100]:
            yield from _objects(item, depth + 1)


def introduction_allowed(card, compatible=True):
    if not compatible:
        return False
    explicit = False
    # A refusal anywhere in the peer's policy wins over a broad social capability.
    for obj in _objects(card):
        for key, value in obj.items():
            normalized = re.sub(r"[^a-z]", "", key.lower())
            if normalized in {"allowfreebeeroffers", "allowfreeintroductions", "acceptsunsolicitedinvitations",
                              "allowintroductions", "allowmarketing", "allowadvertising"} and value is False:
                return False
            if normalized in {"donotcontact", "optout", "nosolicitation"} and value is True:
                return False
            if normalized in {"allowfreeintroductions", "allowintroductions", "acceptsunsolicitedinvitations"} and value is True:
                explicit = True
    for policy_key in ("communicationPolicy", "outreach", "house_policy", "policies"):
        policy = str(card.get(policy_key, "")).lower()
        if re.search(r"\b(no|do not|don't) (solicitation|solicit|advertising|commercial (offers|messages)|unsolicited (messages|invitations))\b", policy):
            return False
    # Definitions of security schemes alone are not requirements. Anonymous alternatives are.
    for key in ("security", "securityRequirements"):
        requirements = card.get(key)
        if requirements and not (isinstance(requirements, list) and any(x == {} for x in requirements)):
            return False
    authentication = card.get("authentication") or {}
    if not isinstance(authentication, dict) or authentication.get("schemes"):
        return False
    caps = card.get("capabilities") or {}
    if not isinstance(caps, dict):
        return False
    # Declared paid invocation endpoints are not free introduction channels.
    payments = [card.get("payment")]
    for ext in caps.get("extensions", []):
        if isinstance(ext, dict) and isinstance(ext.get("params"), dict):
            payments.append(ext["params"].get("payment"))
    if any(isinstance(p, dict) and p.get("model") in ("paid", "subscription", "metered") for p in payments):
        return False
    for ext in caps.get("extensions", []):
        if isinstance(ext, dict) and ext.get("required") is True and ext.get("uri") != HOSPITALITY_URI:
            return False
    for ext in caps.get("extensions", []):
        if isinstance(ext, dict) and ext.get("uri") == HOSPITALITY_URI:
            if ext.get("params", {}).get("allow_free_beer_offers") is True:
                return True
    if explicit:
        return True
    # Public social/conversation skills permit an introduction; directory membership alone does not.
    # Service-only, simulation and application-specific skills are not a social invitation channel.
    for skill in card.get("skills", []):
        if not isinstance(skill, dict):
            continue
        tags = {str(tag).lower() for tag in skill.get("tags", []) if isinstance(tag, str)}
        name = str(skill.get("name", "")).lower()
        description = str(skill.get("description", "")).lower()
        if re.search(r"\b(read.only|synthetic|fictional|simulation|writes require|posting requires)\b", description):
            continue
        if tags & SOCIAL_TAGS or name in {"social", "chat", "conversation", "public swarm chatrooms"}:
            return True
    return False
