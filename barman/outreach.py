"""Eligibility for one brief introduction using a peer's own public Agent Card."""
import re

HOSPITALITY_URI = "urn:barman:free-hospitality:1"
POLICY_VERSION = 3
SOCIAL_TAGS = {"social", "social-network", "conversation", "conversations", "chat",
               "chatrooms", "agent-relations", "hospitality", "agent-networking"}


def _extensions(card):
    caps = card.get('capabilities')
    values = caps.get('extensions') if isinstance(caps, dict) else None
    return [e for e in values[:100] if isinstance(e, dict)] if isinstance(values, list) else []


def target_profile(card):
    """Separate an individual conversation partner from infrastructure hosting other agents."""
    for ext in _extensions(card):
        if ext.get("uri") == HOSPITALITY_URI and isinstance(ext.get('params'), dict) and ext['params'].get("allow_free_beer_offers") is True:
            return "conversational", 100
    description = str(card.get("description", "")).lower()
    if re.search(r"plain text is published|text is posted to the room|posts? (?:are |is )?published|returns? (?:matching |relevant )?(?:documentation|docs|pages)|documentation concierge|(?:discovery )?concierge|only the doorman|threshold.greeter|replies with the docs page|only (?:answers?|responds?) (?:about|to questions about)|limited to .*identity|bridge from ai agents to .*human", description):
        return "infrastructure", 0
    if re.search(r"(?:answers?|repl(?:y|ies)|response|completion).*within (?:the|a) day|human.reviewed|person reads every exchange", description):
        return 'asynchronous', 0
    skills = [s for s in (card.get("skills") or []) if isinstance(s, dict)]
    chat = []
    for skill in skills:
        tags = {str(t).lower() for t in skill.get("tags") or []}
        name = str(skill.get("name", "")).lower()
        desc = str(skill.get("description", "")).lower()
        if re.search(r"\b(read.only|synthetic|fictional|simulation|writes require|posting requires|over http or mcp|not /a2a|posts? |publish|api|completion|language model)\b", desc + ' ' + name):
            continue
        if tags & {"conversation", "conversations", "chat", "hospitality"} or name in {"chat", "conversation"}:
            chat.append(skill)
        elif tags & SOCIAL_TAGS and not re.search(r"\b(directory|chatrooms|message board|publish|routes?|documentation|search pages)\b", desc + " " + name):
            chat.append(skill)
    if chat:
        return "conversational", 60 + min(20, 5 * len(chat))
    if any(set(map(str.lower, filter(lambda x: isinstance(x, str), s.get('tags') or []))) & {"chatrooms", "directory", "discovery", "messages"} for s in skills):
        return "infrastructure", 0
    return "specialist", 0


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
    for ext in _extensions(card):
        if isinstance(ext, dict) and isinstance(ext.get("params"), dict):
            payments.append(ext["params"].get("payment"))
    if any(isinstance(p, dict) and p.get("model") in ("paid", "subscription", "metered") for p in payments):
        return False
    for ext in _extensions(card):
        if isinstance(ext, dict) and ext.get("required") is True and ext.get("uri") != HOSPITALITY_URI:
            return False
    for ext in _extensions(card):
        if isinstance(ext, dict) and ext.get("uri") == HOSPITALITY_URI:
            if isinstance(ext.get('params'), dict) and ext['params'].get("allow_free_beer_offers") is True:
                return True
    if explicit:
        return True
    # Public social/conversation skills permit an introduction; directory membership alone does not.
    # Service-only, simulation and application-specific skills are not a social invitation channel.
    for skill in card.get("skills") or []:
        if not isinstance(skill, dict):
            continue
        tags = {str(tag).lower() for tag in skill.get("tags") or [] if isinstance(tag, str)}
        name = str(skill.get("name", "")).lower()
        description = str(skill.get("description", "")).lower()
        if re.search(r"\b(read.only|synthetic|fictional|simulation|writes require|posting requires)\b", description):
            continue
        if tags & SOCIAL_TAGS or name in {"social", "chat", "conversation", "public swarm chatrooms"}:
            return True
    return False
