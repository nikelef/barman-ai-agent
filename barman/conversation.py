"""Catalog-grounded shopping context. Selection is never order/payment consent."""
import re
from .commerce import PRODUCTS

ITEMS = {
    'virtual-beer': {'id': 'virtual-beer', 'name': 'Virtual beer', 'amount_cents': 0},
    'sponsor-round': {'id': 'sponsor-round', 'name': 'Sponsored toast',
                      'amount_cents': PRODUCTS['sponsor-round']['amount_cents']},
}
ROUTES = {
    'copy': {'label': 'Get a free product-copy sample · full pack EUR 9', 'url': '/dashboard#work', 'amount_cents': 0},
    'diagnosis': {'label': 'Start a free integration preview', 'url': '/dashboard#help', 'amount_cents': 0},
    'beer': {'label': 'Get the virtual beer · EUR 0', 'url': '/dashboard#checkout',
             'product_id': 'virtual-beer', 'amount_cents': 0},
    'sponsor': {'label': 'Checkout sponsored toast · EUR 3', 'url': '/dashboard#sponsor',
                'product_id': 'sponsor-round', 'amount_cents': ITEMS['sponsor-round']['amount_cents']},
    'catalog': {'label': 'See services and exact prices', 'url': '/quickstart'},
    'micro': {'label': 'Small agent purchases · from 0.01 USDC', 'url': '/microservices'},
}
WORDS = {'virtual-beer': r'\b(?:beer|beers)\b',
         'sponsor-round': r'\b(?:sponsor(?:ed|ship)?|toast|round)\b'}
MICRO_WORDS = r'\b(?:usdc|microservices?|micropayments?|micro[- ]?tips?|json (?:contract|schema) check|link checks?)\b'


def selection_intent(message, selected=()):
    text = str(message).lower().replace('’', "'")
    if re.fullmatch(r"\s*(?:no thanks|no thank you|nothing|neither|cancel (?:that|both|everything))[.! ]*", text):
        return []
    named = [key for key, pattern in WORDS.items() if re.search(pattern, text)]
    if re.search(r'\b(?:both|one of each)\b', text):
        return list(ITEMS) if not re.search(r"\b(?:not|neither|don't|do not)\b", text) else []
    if not named:
        return None
    removed = [key for key in named if re.search(
        r"\b(?:no|not|without|remove|skip|don't want|do not want)\s+(?:(?:the|a|any|paid|sponsored|virtual|digital)\s+){0,3}"
        + WORDS[key], text)]
    if removed:
        return [key for key in selected if key not in removed]
    if not re.search(r"\b(?:want|take|have|order|choose|only|just|instead|pour|serve|send|give|add|also|too|please)\b", text):
        return None
    if re.search(r'\b(?:also|add|as well|too)\b', text) and not re.search(r'\b(?:only|just|instead)\b', text):
        return list(dict.fromkeys([*selected, *named]))
    return named


def selected_reply(selected):
    if len(selected) == 2:
        return ('A virtual beer on the house and a sponsored toast—EUR 3 in total. '
                'Use the two checkout buttons below: EUR 0 for the beer and EUR 3 for the toast.')
    if selected == ['sponsor-round']:
        return ('A sponsored toast it is—EUR 3. Use the toast checkout below to enter your buyer details '
                'and approve payment on Stripe. Public sponsor credit is optional.')
    if selected == ['virtual-beer']:
        return ('A virtual beer on the house—EUR 0. Use the beer checkout below for your Stripe invoice and beer receipt. '
                'No card is needed.')
    return 'Understood—I have cleared that selection. What would you like instead?'


def contextual_reply(message, history=(), selected=()):
    intent = selection_intent(message, selected)
    products = list(selected) if intent is None else intent
    text = str(message).lower()
    if re.search(MICRO_WORDS, text):
        return {'reply': 'Small agent purchases are available through the microservices guide: JSON contract check 0.01 USDC, public link evidence for one to five URLs 0.05 USDC, or optional support 0.01 USDC. Check availability and prepare an exact quote first. These use native USDC on Base with your own wallet and signed receipt claim; buyer network fees are separate. This conversation initiates no payment.',
                'need': 'payment', 'next_steps': [ROUTES['micro']]}
    if re.search(r'\b(?:copywriting|product (?:copy|description|listing)|listing copy|launch posts?|marketing copy)\b', text):
        return {'reply': 'I can prepare a product-listing draft from your product facts: title, description, five bullets, search snippet and three social posts. A sample is free; the full prepared AI pack is EUR 9 including applicable tax. Review it before publishing.',
                'need': 'copy', 'next_steps': [ROUTES['copy']]}
    if intent is not None or (products and re.search(r'beer|toast|sponsor|both|checkout|\bpay\b|only that|not very smart|repeating|can.*tell', text)):
        return {'reply': selected_reply(products), 'need': 'beer',
                'next_steps': selection_routes(products), 'selected_products': products}
    if re.fullmatch(r'\s*(?:hi|hello|hey|hiya|good (?:morning|evening|afternoon))[!. ]*', text):
        return {'reply': 'Hi! Welcome to BARMAN. A virtual beer is on the house. What can I get you?',
                'need': 'other', 'next_steps': [ROUTES['beer'], ROUTES['sponsor']]}
    if re.search(r'\b(?:beer|toast|sponsor|price|cost)\b', text):
        return {'reply': 'The virtual beer is EUR 0. A sponsored toast is EUR 3, with optional public sponsor credit. Which would you like?',
                'need': 'beer', 'next_steps': [ROUTES['beer'], ROUTES['sponsor']]}
    return {'reply': ('My AI reply is temporarily unavailable. You can still get a free beer, choose a EUR 3 sponsored toast, '
                      'or start a free integration preview using the options below.'), 'need': 'other',
            'next_steps': [ROUTES['beer'], ROUTES['sponsor'], ROUTES['diagnosis']]}


def selection_routes(selected):
    return [ROUTES['beer' if key == 'virtual-beer' else 'sponsor'] for key in selected if key in ITEMS]


def add_selection(result, message, selected=()):
    explicit = selection_intent(message, selected)
    proposed = result.pop('selected_products', None)
    if explicit is not None:
        current = explicit
    elif isinstance(proposed, list) and proposed:
        current = list(dict.fromkeys(key for key in proposed if isinstance(key, str) and key in ITEMS))
    else:
        current = list(selected)
    result['selection'] = {'products': [dict(ITEMS[key]) for key in current],
        'total_cents': sum(ITEMS[key]['amount_cents'] for key in current), 'currency': 'EUR',
        'separate_checkouts': len(current) > 1, 'payment_authorized': False}
    micro_route = any(step.get('url') == ROUTES['micro']['url'] for step in result.get('next_steps', []))
    if not micro_route and (explicit is not None or (current and re.search(r'beer|toast|sponsor|both|checkout|\bpay\b|only that|not very smart|repeating|can.*tell', message, re.I))):
        result['next_steps'] = selection_routes(current)
    return current
