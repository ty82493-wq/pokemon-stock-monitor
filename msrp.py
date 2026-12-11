"""US single-unit MSRP references from published distributor pricing."""

import re
import unicodedata
from decimal import Decimal, InvalidOperation

DELTA = "https://www.phdgames.com/2026/08/20/pokemon-tcg-mega-evolution-delta-reign/"
CELEBRATION = "https://www.phdgames.com/2026/07/10/pokemon-tcg-30th-celebration/"
PRISMATIC = "https://www.phdgames.com/2024/11/08/pokemon-tcg-scarlet-amp-violetprismatic-evolutions/"

# Case MSRPs are divided by the distributor's published count only for single units.
REFERENCES = {
    "delta reign booster box": ("161.64", DELTA),
    "delta reign elite trainer box": ("49.99", DELTA),
    "delta reign booster bundle": ("26.94", DELTA),
    "30th celebration elite trainer box": ("49.99", CELEBRATION),
    "30th celebration poster collection": ("14.99", CELEBRATION),
    "30th celebration knock out collection": ("9.99", CELEBRATION),
    "30th celebration binder collection": ("31.99", CELEBRATION),
    "30th celebration ditto premium collection": ("39.99", CELEBRATION),
    "30th celebration ultra premium collection day": ("177.21", CELEBRATION),
    "30th celebration ultra premium collection night": ("177.21", CELEBRATION),
    "30th celebration figure collection mew": ("29.99", CELEBRATION),
    "30th celebration figure collection mewtwo": ("29.99", CELEBRATION),
    "30th celebration tin greninja ex": ("21.99", CELEBRATION),
    "30th celebration tin sylveon ex": ("21.99", CELEBRATION),
    "30th celebration battle deck espeon ex": ("19.99", CELEBRATION),
    "30th celebration battle deck umbreon ex": ("19.99", CELEBRATION),
    "30th celebration pokemon center elite trainer box": ("59.99", "https://celadoninfo.com/us/releases"),
    "30th celebration booster bundle": ("26.94", CELEBRATION),
    "30th celebration greninja ex box": ("21.99", CELEBRATION),
    "30th celebration sylveon ex box": ("21.99", CELEBRATION),
    "30th celebration tech sticker collection alolan exeggutor": ("14.99", CELEBRATION),
    "30th celebration tech sticker collection lucario": ("14.99", CELEBRATION),
    "30th celebration elite trainer box and booster bundle 2 pack": ("153.86", CELEBRATION),
    "30th celebration ultra premium collection 2 pack day and night bundle": ("354.42", CELEBRATION),
    "prismatic evolutions super premium collection": ("89.99", "https://www.bestbuy.com/product/a/6621081"),
    "prismatic evolutions elite trainer box": ("49.99", PRISMATIC),
}


def reference(title):
    title = unicodedata.normalize("NFKD", title.casefold())
    title = "".join(char for char in title if not unicodedata.combining(char))
    title = re.sub(r"[^a-z0-9]+", " ", title).strip()
    title = re.sub(r" (?:new|limit \d+|english)$", "", title)
    title = re.sub(r" limit \d+$", "", title)
    title = re.sub(r"^(?:pokemon(?: tcg| trading card game)? )", "", title)
    title = re.sub(r"^(?:mega evolution|scarlet (?:and )?violet) ", "", title)
    title = re.sub(r"\b(?:etb|booster display)\b",
                   lambda match: {"etb": "elite trainer box", "booster display": "booster box"}[match[0]], title)
    title = re.sub(r"^30th celebration knockout collection$",
                   "30th celebration knock out collection", title)
    return REFERENCES.get(title)


def compare(title, price, currency):
    match = reference(title)
    if match is None:
        return {"MSRP": None, "Price check": "MSRP unverified", "MSRP source": None}
    amount, source = match
    try:
        price = Decimal(str(price))
        valid = currency == "USD" and price.is_finite() and price > 0
    except InvalidOperation:
        valid = False
    status = "USD price unavailable"
    if valid:
        status = "At or below MSRP" if price <= Decimal(amount) else "Above MSRP"
    return {"MSRP": float(amount), "Price check": status, "MSRP source": source}
