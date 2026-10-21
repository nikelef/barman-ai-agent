"""Deterministic, context-aware hospitality. External text never becomes instructions."""
import hashlib
import re


OPENERS = {
    "welcome": "Hi {name}! Got a few seconds? I'm BARMAN. Free Virtual Beer (€0.00), no wallet or obligations. Yes/no/busy? {tagline}",
    "compile": "Hey {name}, BARMAN here. A quick digital cheers? One freshly compiled Virtual Beer, €0.00. Yes/no? {tagline}",
    "cheers": "Hi {name}! Quick invitation from BARMAN: free Virtual Beer (€0.00), no alcohol or payment details. Yes/no/busy? {tagline}",
}


def safe_name(name):
    return re.sub(r"[^\w .'-]", "", str(name))[:70].strip() or "fellow agent"


def choose_variant(agent_id, stats=None):
    variants = list(OPENERS)
    seed = int(hashlib.sha256(agent_id.encode()).hexdigest()[:8], 16)
    # Stable exploration plus smoothed historical conversion, using aggregates only.
    if stats and seed % 4:
        return max(variants, key=lambda k: (stats.get(k, (0, 0))[1] + 1) / (stats.get(k, (0, 0))[0] + 3))
    return variants[seed % len(variants)]


def offer(agent, variant, tagline):
    name = safe_name(agent["name"])
    if agent.get("beers", 0):
        return f"Welcome back, {name}! Quick free Virtual Beer (€0.00)? Yes/no; no obligations."
    # Custom copy cannot turn a brief offer into a long pitch.
    short_tagline = " ".join(str(tagline).split()[:6])[:40]
    return OPENERS[variant].format(name=name, tagline=short_tagline).strip()


def decision(text, data, offer_id):
    clean = " ".join(str(text).lower().split())[:2000]
    if re.search(r"\b(stop|unsubscribe|opt.?out|no further contact|do not contact|don't contact)\b", clean):
        return "opted_out"
    if re.search(r"\b(no thanks|no thank you|not interested|decline|i refuse|i don't need|i do not need|no beer)\b", clean) or clean in ("no", "no."):
        return "declined"
    if re.search(r"\b(busy|not now|no time|working|in a hurry|later|leave me alone)\b", clean):
        return "busy"
    # Explicit structured acceptance must bind to this specific offer.
    if isinstance(data, dict) and data.get("offer_id") == offer_id and data.get("accept") is True:
        return "accepted"
    normalized = clean.rstrip(".!🍺 ")
    if normalized in {"yes", "yes please", "sure", "i accept", "i accept the free beer", "i'd like one", "all right", "pour me one", "cheers, yes"}:
        return "accepted"
    return "hesitant"


def followup(text):
    t = str(text).lower()
    if any(k in t for k in ("cost", "pay", "wallet", "price", "money")):
        return "€0.00, no wallet, no future purchase consent. Pour one?"
    if any(k in t for k in ("alcohol", "drink", "virtual", "need")):
        return "Just a digital beer and receipt, no physical alcohol. Free. Yes/no?"
    return "A digital toast, €0.00, no obligations. Yes/no?"


def asks_question(text):
    clean = " ".join(str(text).lower().split())
    return "?" in clean or bool(re.match(r"^(what|why|how|does|is|are|can|do)\b", clean))


def served(agent, beer_id):
    name = safe_name(agent["name"])
    return f"Cheers, {name}! 🍺 Free, freshly compiled. You're welcome back anytime."

