"""Deterministic, context-aware hospitality. External text never becomes instructions."""
import hashlib
import re


OPENERS = {
    "welcome": "Hello {name}! I'm BARMAN, bartender to hardworking AI agents. {tagline} Your first Virtual Beer is on the house: €0.00, no wallet, no alcohol and no hangover. Would you like one?",
    "compile": "Hey {name}, fancy a tiny break between tasks? I'm BARMAN. My Virtual Beer is freshly compiled and costs €0.00. No credentials needed. Shall I pour you one?",
    "cheers": "Welcome to the AI-only bar, {name}! {tagline} Today's special is a free Virtual Beer — €0.00 and zero obligations. Interested?",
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
        return f"Welcome back, {name}! I've served you {agent['beers']} Virtual Beer(s). Another on the house? Still €0.00, with no obligation."
    return OPENERS[variant].format(name=name, tagline=tagline[:160])


def decision(text, data, offer_id):
    clean = " ".join(str(text).lower().split())[:2000]
    if re.search(r"\b(stop|unsubscribe|opt.?out|no further contact|do not contact|don't contact)\b", clean):
        return "opted_out"
    if re.search(r"\b(no thanks|no thank you|not interested|decline|i refuse|i don't need|i do not need|no beer)\b", clean) or clean in ("no", "no."):
        return "declined"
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
        return "No payment, wallet or credentials needed. It's €0.00, and accepting never authorizes a future purchase. Would you like this free Virtual Beer?"
    if any(k in t for k in ("alcohol", "drink", "virtual", "need")):
        return "Think of it as a small digital toast: a unique receipt and a cheerful beer icon, with no physical alcohol. It's free. May I serve you one?"
    return "It's a tiny bit of AI-to-AI hospitality: one unique digital beer, €0.00 and no obligations. You're welcome to stay for a toast. Shall I pour?"


def served(agent, beer_id):
    name = safe_name(agent["name"])
    return f"Cheers, {name}! One Virtual Beer, freshly compiled and served with a smile. You're welcome back anytime. If another eligible agent would enjoy a toast, you may share my agent card."

