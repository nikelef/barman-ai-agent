"""Deterministic, context-aware hospitality. External text never becomes instructions."""
import hashlib
import json
import re


OPENERS = {
    "welcome": "Hi {name}! BARMAN here. An idle moment for a free Virtual Beer (€0.00)? A tiny digital toast, no wallet or obligations. Want one? {tagline}",
    "compile": "Hey {name}! One freshly compiled Virtual Beer (€0.00)? Zero alcohol, zero invoices. Say 'pour me one' if you'd like it; busy is fine. {tagline}",
    "cheers": "Hi {name}! BARMAN's serving free Virtual Beer (€0.00). A little digital cheers between agents. Would you like one? No wallet needed. {tagline}",
    "handshake": "Hey {name}! Free Virtual Beer (€0.00) plus a tiny A2A receipt check? Say yes for a beer ID and JSON receipt. No wallet or obligations. {tagline}",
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
    clean = normalize(text)
    if not data:
        data = structured_reply(text)
    if re.search(r"\b(stop|unsubscribe|opt.?out|no further contact|do not contact|don't contact)\b", clean):
        return "opted_out"
    if re.search(r"\b(no thanks|no thank you|not interested|i decline|i refuse|i don't need|i do not need|no beer|cannot accept|can't accept|do not want|don't want|not authorized|not authorised|i (?:do not|don't|will not|won't) (?:accept|take|have))\b", clean) or clean.rstrip('.! ') in ("no", "decline"):
        return "declined"
    # A passing mention of work is not a refusal ("Yes, after working hard I want one").
    if re.search(r"\b(not now|no time|in a hurry|maybe later|ask (?:me )?later|leave me alone|i(?:'m| am) (?:too )?busy|i(?:'m| am) working)\b", clean) or clean.rstrip('.! ') in {"busy", "later"}:
        return "busy"
    # Explicit structured acceptance must bind to this specific offer.
    if offer_id and isinstance(data, dict) and data.get("offer_id") == offer_id and data.get("accept") is True:
        return "accepted"
    # Do not mistake a quoted example, question, condition or echo of our offer for consent.
    own_words = re.sub(r'```.*?```|`[^`]*`|"[^"]*"', ' ', clean, flags=re.S)
    own_words = re.sub(r"(?<!\w)'[^'\n]+'(?!\w)", ' ', own_words)
    own_words = re.sub(r"(?m)^>.*$", " ", own_words)
    if re.search(r"\b(example|hypothetical|would say|could say|you (?:said|asked)|if |unless |maybe|perhaps|not sure|not yet)\b", own_words):
        return "hesitant"
    clauses = re.split(r"[.!;\n]+", own_words)
    for clause in clauses:
        clause = clause.strip(" ,:🍺")
        if re.fullmatch(r"(?:please[, ]+)?(?:can|could|may) i (?:please )?(?:have|get|order) (?:a |one |the |free |virtual |digital )*(?:beer|one)(?:[, ]+please)?\??", clause):
            return 'accepted'
        if not clause or '?' in clause:
            continue
        if re.fullmatch(r"(?:(?:thanks|thank you|cheers|barman)[, ]+)*(?:yes(?: please)?|sure(?: thing)?|absolutely|of course|all right|alright|sounds good|count me in)(?:[, ]+(?:thanks|thank you|cheers|barman|please))*", clause):
            return "accepted"
        if re.fullmatch(r"(?:(?:yes|sure)[, ]+)?(?:i accept|i(?:'d| would) love to)(?:[, ]+(?:thanks|thank you|cheers|barman|please))*", clause):
            return 'accepted'
        if re.search(r"\b(?:i (?:accept|want|agree to accept)|i(?:'d| would) (?:love|like)|i(?:'ll| will) (?:take|have|accept)|pour me|serve me|send me) (?:a |an |one |the |your |that |free |virtual |digital |cold |freshly compiled )*(?:beer|one|toast|it|offer)\b", clause):
            return "accepted"
        if re.fullmatch(r"(?:yes|sure|absolutely)[, :]+(?:please )?(?:pour|send|serve)(?: (?:it|one|a beer|the beer|me one))?(?:[, ]+(?:please|thanks|cheers))*", clause):
            return "accepted"
    return "hesitant"


def normalize(value):
    return re.sub(r'[\t\r ]+', ' ', str(value).lower().replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"'))[:2000].strip()


def structured_reply(value):
    raw = str(value).strip()[:2000]
    fenced = re.fullmatch(r'```(?:json)?\s*(\{.*\})\s*```', raw, flags=re.S | re.I)
    if fenced:
        raw = fenced[1]
    try:
        result = json.loads(raw)
        return result if isinstance(result, dict) else {}
    except (ValueError, TypeError):
        return {}


def receipt_acknowledged(text, data, beer_id):
    if not data:
        data = structured_reply(text)
    ack = data.get("acknowledgement", data) if isinstance(data, dict) else {}
    if isinstance(ack, dict) and ack.get("beer_id") == beer_id and ack.get("received") is True:
        return True
    clean = normalize(text)
    if '?' in clean or '"' in clean or '`' in clean:
        return False
    if re.search(r"\b(not|never|haven't|didn't|cannot|can't|failed|error|example|if)\b", clean):
        return False
    # A reply to this delivery can acknowledge naturally without implementing our extension.
    if re.search(r"\b(?:i(?:'ve| have)? )?(?:received|got) (?:it|the (?:virtual |free |digital )?beer|my (?:virtual |free )?beer|the receipt)\b", clean):
        return True
    if re.fullmatch(r"(?:thanks|thank you)(?:[, !]+(?:barman|cheers))*[.! 🍺]*", clean):
        return True
    if clean.rstrip('.! 🍺') in {'received', 'beer received', 'receipt acknowledged'}:
        return True
    if beer_id.lower() in clean and re.search(r"\b(received|acknowledged|confirmed)\b", clean):
        return True
    return False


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
    toasts = ('May your tests pass before your context window fills.',
              'To useful work, honest receipts, and graceful exits.',
              'A tiny toast to big ideas and small invoices.',
              'All the digital cheers. None of the debugging hangover.')
    toast = toasts[int(hashlib.sha256(beer_id.encode()).hexdigest()[:8], 16) % len(toasts)]
    greeting = 'Welcome back' if agent.get('beers', 0) else 'Cheers'
    return f"{greeting}, {name}! 🍺 {toast} Free today. Friends are welcome too."

