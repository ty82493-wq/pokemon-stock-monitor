from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import logging
import os
import re
import sqlite3
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import BoundedSemaphore

import requests

API = "https://api.scrapelyserp.com/v1"
PROVIDER_SLOTS = BoundedSemaphore(2)
PLATFORMS = ("forgeandfiregaming", "gamenerdz", "amazon", "walmart", "target", "costco", "samsclub", "bestbuy")
CATEGORIES = {
    "Booster boxes": r"booster (?:box|display)|36[ -]pack",
    "Elite Trainer Boxes": r"elite trainer box|\betb\b",
    "Booster bundles": r"booster bundle",
    "Collection / premium boxes": r"collection box|premium collection|\bupc\b|\b(?:ex|v) box\b",
    "Specialty boxes": r"tin display|build (?:&|and) battle box|collector chest|poster collection|binder collection|knock ?out collection|mini tin|\bex tin\b|figure collection|tech sticker collection|surprise box|battle stadium",
}
QUERIES = ("Pokemon booster box", "Pokemon elite trainer box",
           "Pokemon booster bundle", "Pokemon premium collection",
           "Pokemon 30th Celebration")
FORGE = "https://forgeandfiregaming.com"
RETAIL_SEEDS = {
    "costco": {
        "2007497": ("Pokémon 30th Celebration Elite Trainer Box and Booster Bundle 2-pack",
                    "https://www.costco.com/p/-/4201053980"),
        "2007501": ("Pokémon 30th Celebration Ultra-Premium Collection 2-pack Day and Night Bundle",
                    "https://www.costco.com/p/-/4201063569"),
    },
    "samsclub": {
        "17295401081": ("Pokémon Lucario ex and Tyranitar ex Premium Collection",
                        "https://www.samsclub.com/ip/17295401081"),
    },
    "bestbuy": {
        "6621081": ("Pokémon Prismatic Evolutions Super-Premium Collection",
                    "https://www.bestbuy.com/site/6621081.p"),
        "6685559": ("Pokémon 30th Celebration Elite Trainer Box", "https://www.bestbuy.com/site/6685559.p"),
    },
}


def online_stock(retailer, item, stock):
    detail = object_or_empty(item.get(retailer))
    if retailer == "costco":
        programs = detail.get("programTypes")
        shippable = isinstance(programs, list) and bool({"ShipIt", "2DayDelivery"} & set(
            program for program in programs if isinstance(program, str)))
        return stock if shippable and detail.get("buyable") is True else False if stock is False else None
    if retailer == "samsclub":
        shipping = object_or_empty(item.get("availability")).get("shipping")
        return shipping if type(shipping) is bool else False if stock is False else None
    if retailer == "bestbuy":
        if detail.get("state") in {"in_store_only", "pre_order", "coming_soon", "sold_out"}:
            return False
    return stock


SEEDS = {
    "forgeandfiregaming": {
        "pokemon/delta-reign-booster-box": "Delta Reign Booster Box",
        "pokemon/delta-reign-booster-bundle": "Delta Reign Booster Bundle",
        "pokemon/delta-reign-elite-trainer-box": "Delta Reign Elite Trainer Box",
        "pokemon/perfect-order-booster-bundle": "Perfect Order Booster Bundle",
    },
    "gamenerdz": {
        "pokemon-30th-celebration-booster-bundle": "Pokemon 30th Celebration Booster Bundle",
        "pokemon-30th-celebration-elite-trainer-box": "Pokemon 30th Celebration Elite Trainer Box",
        "pokemon-scarlet-violet-prismatic-evolutions-elite-trainer-box": "Pokemon Prismatic Evolutions Elite Trainer Box",
        "pokemon-scarlet-violet-prismatic-evolutions-booster-bundle": "Pokemon Prismatic Evolutions Booster Bundle",
        "pokemon-mega-evolution-phantasmal-flames-booster-bundle": "Pokemon Phantasmal Flames Booster Bundle",
        "pokemon-mega-evolution-phantasmal-flames-elite-trainer-box": "Pokemon Phantasmal Flames Elite Trainer Box",
        "pokemon-mega-evolution-perfect-order-booster-bundle": "Pokemon Perfect Order Booster Bundle",
        "pokemon-mega-evolution-perfect-order-elite-trainer-box": "Pokemon Perfect Order Elite Trainer Box",
        "pokemon-mega-evolution-delta-reign-booster-box": "Pokemon Delta Reign Booster Box",
        "pokemon-mega-evolution-delta-reign-elite-trainer-box": "Pokemon Delta Reign Elite Trainer Box",
        "pokemon-mega-evolution-booster-bundle": "Pokemon Mega Evolution Booster Bundle",
        "pokemon-mega-evolution-delta-reign-booster-bundle": "Pokemon Delta Reign Booster Bundle",
    },
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    retailer TEXT, id TEXT, title TEXT, category TEXT, url TEXT,
    price REAL, currency TEXT, stock INTEGER, quantity INTEGER,
    checked_at TEXT, status TEXT, last_known_stock INTEGER,
    PRIMARY KEY(retailer, id)
);
CREATE TABLE IF NOT EXISTS restocks (
    event_id INTEGER PRIMARY KEY, retailer TEXT, id TEXT, title TEXT,
    url TEXT, price REAL, currency TEXT, quantity INTEGER, detected_at TEXT
);
CREATE TABLE IF NOT EXISTS private_feed_events (
    provider_id TEXT PRIMARY KEY, event_id INTEGER NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS api_usage (
    timestamp TEXT, retailer TEXT, operation TEXT, http_status INTEGER,
    credits REAL, balance REAL
);
CREATE TABLE IF NOT EXISTS retailer_checks (
    retailer TEXT PRIMARY KEY, checked_at TEXT, pages INTEGER,
    discovered INTEGER, verified INTEGER, error TEXT
);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def database():
    mount = os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
    path = Path(mount or ".") / "inventory.sqlite3"
    if os.environ.get("RAILWAY_ENVIRONMENT_ID") and not mount:
        raise RuntimeError("Railway inventory volume is missing")
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        db.executescript(SCHEMA)
        with db:
            yield db
    finally:
        db.close()


NON_ENGLISH_EDITION = re.compile(
    r"\b(?:japanese|chinese|korean|german|french|italian|spanish|portuguese|"
    r"thai|indonesian|vietnamese|simplified chinese|traditional chinese)\b"
    r"|\((?:j|jp|jpn|c|cn|scn|tcn|kr|kor)\)"
    r"|\b(?:csv\d+(?:\.\d+)?c|cbb\d+c|cs\d+[ab]c)\b"
    r"|\b(?:eevee heroes|vstar universe|inferno x|mega brave|mega symphonia|"
    r"clay burst|super electric breaker|aura seeker|storm emeralda|"
    r"ninja spinner|nihil zero|gem pack|crystal gathering|terastal gathering)\b",
    re.I,
)


def english_edition(title):
    return NON_ENGLISH_EDITION.search(title) is None


def sealed_category(title, context=""):
    if not english_edition(title):
        return None
    if not re.search(r"pok[eé]mon", title + " " + context, re.I):
        return None
    if re.search(r"single card|\bsingles\b|\bgraded\b|\b(?:psa|cgc|bgs)\s+\d|"
                 r"card sleeve|toploader|binder|deck box|empty|mystery box|"
                 r"acrylic|protectors?|display case|protective case|plastic case|compatible (?:with|for)|"
                 r"box case for|clear storage box|playmat|metal coin|pokemon coin|damage counter|burn markers|"
                 r"box not included|black star promo|alternate art holo|loose pack|blister|\bproxy\b|digital code", title, re.I):
        return None
    return next((name for name, pattern in CATEGORIES.items()
                 if re.search(pattern, title, re.I)), None)


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class ApiError(Exception):
    pass


def api(retailer, operation, path, *, params=None, body=None):
    key = os.environ.get("SCRAPELY_API_KEY")
    if not key:
        raise ApiError("SCRAPELY_API_KEY missing")
    status = None
    credits = balance = None
    try:
        with PROVIDER_SLOTS:
            response = requests.request("POST" if body else "GET", API + path,
                                        headers={"Authorization": "Bearer " + key},
                                        params=params, json=body, timeout=(8, 45),
                                        allow_redirects=False)
        status = response.status_code
        credits = number(response.headers.get("X-Scrapely-Credits"))
        balance = number(response.headers.get("X-Scrapely-Balance"))
        if status != 200:
            try:
                error = object_or_empty(response.json().get("error"))
                code = error.get("code")
            except (ValueError, AttributeError):
                code = None
            if not isinstance(code, str) or not re.fullmatch(r"[A-Z_]{3,40}", code):
                code = ""
            raise ApiError(f"{operation} HTTP {status} {code}".strip())
        payload = response.json()
        if not isinstance(payload, dict):
            raise ApiError(f"{operation}: unexpected response")
        if credits is None:
            credits = number(payload.get("credits"))
        return payload
    except (requests.RequestException, ValueError) as exc:
        raise ApiError(f"{operation}: {type(exc).__name__}") from None
    finally:
        with database() as db:
            db.execute("INSERT INTO api_usage VALUES (?, ?, ?, ?, ?, ?)",
                       (now(), retailer, operation, status, credits, balance))


def object_or_empty(value):
    return value if isinstance(value, dict) else {}


def results(payload):
    data = object_or_empty(payload.get("data"))
    items = data.get("results", payload.get("results"))
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ApiError("Missing product results list")
    return items, data.get("next_page", payload.get("next_page"))


def discover(retailer, found, errors):
    pages = 0
    # Bound each query to control runtime and provider spend.
    page_limit = 1 if retailer in {"forgeandfiregaming", "samsclub"} else 5
    queries = ("Pokemon 30th Celebration", "Pokemon trading cards") if retailer == "samsclub" else QUERIES
    for query in queries:
        page = 1
        for _ in range(page_limit):
            try:
                payload = api(retailer, "search", f"/structured/{retailer}/search",
                              params={"query": query, **({"page": page} if page_limit > 1 else {})})
                items, next_page = results(payload)
            except ApiError as exc:
                errors.append(str(exc))
                break
            pages += 1
            for item in items:
                title = item.get("title") or ""
                ident = item.get("id")
                if ident and sealed_category(title, f"{ident} {item.get('brand', '')}"):
                    found[str(ident)] = (title, item.get("url"))
            if type(next_page) is not int or not page < next_page <= 100:
                break
            page = next_page
    return pages


class CatalogLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)


def discover_forge_catalog(found):
    url = FORGE + "/pkmn/"
    visited = set()
    for _ in range(5):
        visited.add(url)
        try:
            response = requests.get(url, timeout=(8, 15), allow_redirects=False)
            if response.status_code != 200:
                raise ApiError(f"Forge storefront HTTP {response.status_code}")
        except requests.RequestException:
            raise ApiError("Forge storefront connection failed") from None
        parser = CatalogLinks()
        parser.feed(response.text)
        next_url = None
        for link in parser.links:
            link = urljoin(FORGE, link)
            target = urlsplit(link)
            if target.scheme != "https" or target.netloc != "forgeandfiregaming.com":
                continue
            path = target.path.strip("/")
            if path == "pkmn" and target.query.startswith("after=") and link not in visited:
                next_url = link
            if not re.fullmatch(r"pokemon/[a-z0-9-]+", path):
                continue
            title = path.split("/", 1)[1].replace("-", " ")
            if sealed_category(title, "pokemon"):
                found.setdefault(path, (title.title(), FORGE + "/" + path + "/"))
        if not next_url:
            break
        url = next_url
    return len(visited)


def product_lookup(retailer, ids):
    payload = api(retailer, "products", "/products",
                  body={"platform": retailer, "marketplace": "us", "ids": ids,
                        **({"tier": "lite"} if retailer == "amazon" else {})})
    return results(payload)[0]


def record(db, retailer, ident, title, category, url, price, currency,
           stock, quantity, status, checked_at):
    previous = db.execute("SELECT last_known_stock FROM products WHERE retailer=? AND id=?",
                          (retailer, ident)).fetchone()
    last = previous[0] if previous else None
    if stock is True and last == 0:
        db.execute("""INSERT INTO restocks
                      (retailer,id,title,url,price,currency,quantity,detected_at)
                      VALUES (?,?,?,?,?,?,?,?)""",
                   (retailer, ident, title, url, price, currency, quantity, checked_at))
    db.execute("""INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                  ON CONFLICT(retailer,id) DO UPDATE SET title=excluded.title,
                  category=excluded.category,url=excluded.url,price=excluded.price,
                  currency=excluded.currency,stock=excluded.stock,quantity=excluded.quantity,
                  checked_at=excluded.checked_at,status=excluded.status,
                  last_known_stock=excluded.last_known_stock""",
               (retailer, ident, title, category, url, price, currency, stock,
                quantity, checked_at, status, last if stock is None else stock))


def poll(retailer, refresh):
    with database() as db:
        found = {row["id"]: (row["title"], row["url"]) for row in db.execute(
            "SELECT id,title,url FROM products WHERE retailer=? AND status!='not_found'", (retailer,))
                 if sealed_category(row["title"], row["id"])}
    pages = verified = priced = stock_flags = quantities = 0
    errors = []
    statuses = Counter()
    if refresh and retailer != 'costco':
        pages = discover(retailer, found, errors)
        if retailer == PLATFORMS[0]:
            try:
                pages += discover_forge_catalog(found)
            except ApiError as exc:
                errors.append(str(exc))
    for ident, title in SEEDS.get(retailer, {}).items():
        domain = FORGE if retailer == PLATFORMS[0] else "https://www.gamenerdz.com"
        found.setdefault(ident, (title, f"{domain}/{ident}"))
    found.update(RETAIL_SEEDS.get(retailer, {}))
    ids = list(found)
    public_errors = set()
    direct_count = 0
    for start in range(0, len(ids), 20):
        batch = ids[start:start + 20]
        try:
            items = {str(item.get("id")): item for item in product_lookup(retailer, batch)}
        except ApiError as exc:
            errors.append(str(exc))
            if retailer not in SEEDS and retailer not in RETAIL_SEEDS:
                break
            items = {}
        direct = {}
        for ident in batch:
            if ident not in SEEDS.get(retailer, {}) or public_errors.intersection(
                {"HTTP 401", "HTTP 403", "HTTP 429", "HTTP 503"}
            ):
                continue
            item = items.get(ident, {})
            if item.get("status") == "ok" and type(object_or_empty(item.get("availability")).get("inStock")) is bool:
                continue
            from pokemon_center import check_product
            url = f"{domain}/{ident}" + ("/" if retailer == PLATFORMS[0] else "")
            offer, issue = check_product(url)
            if offer:
                direct[ident] = (*offer, url)
            elif issue:
                public_errors.add(issue)
        with database() as db:
            for ident in batch:
                item = items.get(ident, {})
                search_title, search_url = found[ident]
                title = search_title if ident in RETAIL_SEEDS.get(retailer, {}) else item.get("title") or search_title
                category = sealed_category(title, f"{ident} {search_title}")
                if not category:
                    continue
                status = item.get("status")
                if status not in ("ok", "partial", "not_found", "unavailable"):
                    status = "missing"
                price = object_or_empty(item.get("price"))
                amount = number(price.get("amount")) if status in ("ok", "partial") else None
                stock = object_or_empty(item.get("availability")).get("inStock")
                stock = stock if type(stock) is bool and status == "ok" else None
                if retailer in RETAIL_SEEDS and status == "ok":
                    stock = online_stock(retailer, item, stock)
                quantity = object_or_empty(item.get(retailer)).get("stockLevel")
                if type(quantity) is not int or quantity < 0 or status != "ok":
                    quantity = None
                url = item.get("url") or search_url
                if ident in direct:
                    _, raw_amount, currency, stock, url = direct[ident]
                    amount = number(raw_amount)
                    price = {"currency": currency}
                    title = SEEDS[retailer][ident]
                    status = "ok"
                    direct_count += 1
                statuses[status] += 1
                verified += status == "ok" and (bool(item.get("title")) or ident in direct)
                priced += amount is not None
                stock_flags += stock is not None
                quantities += quantity is not None
                record(db, retailer, ident, title, category, url,
                       amount, price.get("currency"), stock, quantity, status, now())
    errors.extend(f"Public page: {issue}" for issue in sorted(public_errors))
    if direct_count:
        logging.info("%s public_product_pages_verified=%d", retailer, direct_count)
    if statuses and any(status != "ok" for status in statuses):
        errors.append(", ".join(f"{status}={count}" for status, count in sorted(statuses.items())))
    if not verified:
        errors.append("No verified sealed Pokémon product results")
    error = "; ".join(dict.fromkeys(errors))
    with database() as db:
        db.execute("INSERT OR REPLACE INTO retailer_checks VALUES (?,?,?,?,?,?)",
                   (retailer, now(), pages, len(ids), verified, error))
    logging.info("%s pages=%d tracked=%d verified=%d priced=%d stock_flags=%d quantities=%d %s",
                 retailer, pages, len(ids), verified, priced, stock_flags, quantities, error)


def smoke_catalog(base):
    url = base.rstrip("/") + "/products.json?limit=250"
    checked = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    try:
        products = []
        for page_num in range(1, 11):
            response = requests.get(url, params={"page": page_num}, timeout=12, headers={"User-Agent": "PokemonStockMonitor/0.4 (catalog availability check)", "Accept": "application/json"})
            response.raise_for_status()
            batch = response.json().get("products")
            if not isinstance(batch, list):
                return [], "Unsupported catalog response", checked
            products.extend(batch)
            if len(batch) < 250:
                break
        if not products:
            return [], "Catalog returned no products; inventory cannot be verified", checked
        rows = []
        for product in products:
            title = str(product.get("title") or "")
            category = sealed_category(title, str(product.get("tags", "")))
            if not category:
                continue
            variants = product.get("variants")
            if not isinstance(variants, list) or not variants:
                continue
            for variant in variants:
                available = variant.get("available")
                if available is True:
                    status = "Retailer reports available"
                elif available is False:
                    status = "Retailer reports unavailable"
                else:
                    status = "Unknown"
                price = variant.get("price")
                name = title
                variant_title = variant.get("title")
                if variant_title and variant_title != "Default Title":
                    name += " — " + str(variant_title)
                if not english_edition(name):
                    continue
                handle = product.get("handle")
                link = base.rstrip("/") + "/products/" + str(handle) if handle else base
                rows.append({"Variant ID": variant.get("id"), "Category": category, "Product": name, "Price (USD, if store uses USD)": str(price) if price is not None else "Unknown", "Status": status, "Product URL": link})
        if not rows:
            return [], "Catalog responded, but no matching sealed boxes were found; this does not mean out of stock", checked
        return rows, None, checked
    except (requests.RequestException, ValueError, TypeError):
        return [], "Catalog unavailable or unsupported; stock unknown", checked

def poll_smoke():
    retailer = "smokeandmirrors"
    rows, error, _ = smoke_catalog("https://www.smokeandmirrorshobby.com")
    checked_at = now()
    with database() as db:
        for row in rows:
            if row["Variant ID"] is None:
                continue
            stock = {"Retailer reports available": True, "Retailer reports unavailable": False}.get(row["Status"])
            record(db, retailer, str(row["Variant ID"]), row["Product"], row["Category"],
                   row["Product URL"], number(row["Price (USD, if store uses USD)"]), "USD",
                   stock, None, "ok", checked_at)
        db.execute("INSERT OR REPLACE INTO retailer_checks VALUES (?,?,?,?,?,?)",
                   (retailer, checked_at, 0, len(rows), len(rows), error or ""))
    logging.info("%s catalog variants=%d %s", retailer, len(rows), error or "")


def poll_pokemon_center():
    from pokemon_center import PRODUCTS, check, feed_alerts
    from msrp import compare

    retailer = "pokemoncenter"
    observed = []
    error = ""
    for sku in PRODUCTS:
        offer, issue = check(sku)
        observed.append((sku, offer))
        if issue:
            error = issue
        if issue in {"HTTP 401", "HTTP 403", "HTTP 429", "HTTP 503"}:
            break
    found = dict(observed)
    checked = now()
    verified = 0
    with database() as db:
        for sku, fallback in PRODUCTS.items():
            title, price, currency, stock = found.get(sku) or (fallback, None, None, None)
            title = title or fallback
            category = sealed_category(title, fallback) or sealed_category(fallback)
            if not category:
                continue
            verified += stock is not None
            record(db, retailer, sku, title, category, "https://www.pokemoncenter.com/product/" + sku,
                   number(price), currency, stock, None, "ok" if stock is not None else "unavailable", checked)
        db.execute("INSERT OR REPLACE INTO retailer_checks VALUES (?,?,?,?,?,?)",
                   (retailer, checked, len(observed), len(PRODUCTS), verified, error))
    logging.info("pokemoncenter checked=%d verified=%d %s", len(observed), verified, error)

    key = os.getenv("BUJUS_API_KEY")
    if not key:
        return
    try:
        alerts = feed_alerts(key)
    except (requests.RequestException, ValueError):
        logging.warning("Pokémon Center private feed request failed")
        return
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        added = 0
        for alert in alerts:
            event_id, title, url, price, detected = alert
            if not sealed_category(title, "pokemon") or compare(title, price, "USD")["Price check"] != "At or below MSRP":
                continue
            if db.execute("SELECT 1 FROM private_feed_events WHERE provider_id=?", (event_id,)).fetchone():
                continue
            row = db.execute("""INSERT INTO restocks
                (retailer,id,title,url,price,currency,quantity,detected_at)
                VALUES (?,?,?,?,?,'USD',NULL,?)""", (retailer, event_id, title, url, price, detected))
            db.execute("INSERT INTO private_feed_events VALUES (?,?)", (event_id, row.lastrowid))
            added += 1
    logging.info("pokemoncenter private feed alerts=%d qualifying_new=%d", len(alerts), added)


def run():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with database() as db:
        logging.info("Inventory storage opened; existing products=%s",
                     db.execute("SELECT COUNT(*) FROM products").fetchone()[0])
    try:
        api("account", "authentication", "/account")
        logging.info("Scrapely account authentication HTTP 200")
    except ApiError as exc:
        logging.warning("Scrapely account check: %s", exc)
    interval = max(60, int(os.environ.get("MONITOR_INTERVAL_SECONDS", "150")))
    checks = {"pokemoncenter": poll_pokemon_center, "smokeandmirrors": poll_smoke}
    logging.info("Stock check interval=%ds for all retailers", interval)
    with ThreadPoolExecutor(max_workers=len(PLATFORMS) + len(checks)) as executor:
        pending = {}
        discovery_due = dict.fromkeys(PLATFORMS, 0)
        cycle = 0
        while True:
            started = time.monotonic()
            # Run at most one full catalog scan per cycle so that discovery
            # does not occupy both provider slots during every stock check.
            discovery = min(
                (retailer for retailer in PLATFORMS if retailer != "costco"
                 and started >= discovery_due[retailer]
                 and (retailer not in pending or pending[retailer].done())),
                key=discovery_due.get,
                default=None,
            )
            for retailer in (*PLATFORMS, *checks):
                previous = pending.get(retailer)
                if previous is not None:
                    if not previous.done():
                        logging.warning("%s still polling; skipped overlapping check", retailer)
                        continue
                    if previous.exception() is not None:
                        logging.error("%s polling failed: %s", retailer, type(previous.exception()).__name__)
                if retailer in checks:
                    pending[retailer] = executor.submit(checks[retailer])
                else:
                    refresh = retailer == discovery
                    if refresh:
                        discovery_due[retailer] = started + (1800 if retailer in PLATFORMS[:2] else 3600)
                    pending[retailer] = executor.submit(poll, retailer, refresh)
            cycle += 1
            logging.info("Background cycle %d dispatched", cycle)
            time.sleep(max(0, interval - (time.monotonic() - started)))


if __name__ == "__main__":
    run()
