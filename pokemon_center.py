"""Read stock from public US Pokémon Center product-page structured data."""

import json
import re

import requests

PRODUCTS = {
    "10-10447-111": "Pokémon 30th Celebration Pokémon Center Elite Trainer Box",
    "10-10438-111": "Pokémon Center Delta Reign Elite Trainer Box",
    "10-10439-109": "Pokémon Delta Reign Booster Bundle",
    "10-10446-120": "Pokémon Delta Reign Booster Box",
}


def read_offer(html):
    observations = set()
    for block in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
                            html, re.I | re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        nodes = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
        if not isinstance(nodes, list):
            continue
        for node in nodes:
            if not isinstance(node, dict) or node.get("@type") != "Product":
                continue
            title = node.get("name")
            if not isinstance(title, str):
                continue
            offers = node.get("offers")
            for offer in offers if isinstance(offers, list) else [offers]:
                if not isinstance(offer, dict) or offer.get("@type", "Offer") != "Offer":
                    continue
                availability = offer.get("availability")
                price = offer.get("price")
                currency = offer.get("priceCurrency")
                if (not isinstance(availability, str) or not isinstance(price, (str, float, int))
                        or currency != "USD"):
                    continue
                stock = {"https://schema.org/InStock": True, "http://schema.org/InStock": True,
                         "https://schema.org/OutOfStock": False, "http://schema.org/OutOfStock": False,
                         "https://schema.org/SoldOut": False, "http://schema.org/SoldOut": False}.get(availability)
                if stock is not None:
                    observations.add((title, str(price), currency, stock))
    return observations.pop() if len(observations) == 1 else None


def check_product(url):
    try:
        response = requests.get(url, timeout=(5, 10), allow_redirects=False,
                                headers={"User-Agent": "PokemonStockMonitor/1.0"})
    except requests.RequestException:
        return None, "Connection failed"
    if response.status_code != 200:
        return None, f"HTTP {response.status_code}"
    offer = read_offer(response.text)
    return offer, "" if offer else "No explicit stock signal"


def check(sku):
    return check_product("https://www.pokemoncenter.com/product/" + sku)


def feed_alerts(key):
    """Fetch recent high-confidence US restocks for private device delivery."""
    from datetime import datetime, timezone
    from math import isfinite
    from urllib.parse import urlsplit

    response = requests.post(
        "https://bujusjuj.us/mcp", allow_redirects=False, timeout=(5, 15),
        headers={"Authorization": "Bearer " + key, "Accept": "application/json"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
              "params": {"name": "get_in_stock_now", "arguments": {
                  "retailer": "pokemoncenter", "kind": "restock", "minutes": 5,
                  "minConfidence": "high", "maxMarkupPct": 0, "limit": 100}}},
    )
    if response.status_code != 200:
        raise ValueError("Feed returned an error")
    try:
        result = response.json()["result"]
        if result.get("isError"):
            raise ValueError("Feed tool returned an error")
        alerts = json.loads(result["content"][0]["text"])["alerts"]
    except (TypeError, AttributeError, IndexError, KeyError) as exc:
        raise ValueError("Unexpected feed response") from exc
    if not isinstance(alerts, list):
        raise ValueError("Unexpected alert list")
    verified_alerts = []
    checked = datetime.now(timezone.utc)
    for alert in alerts:
        if (not isinstance(alert, dict) or alert.get("retailer") != "pokemoncenter"
                or alert.get("kind") != "restock" or alert.get("confidence") != "high"
                or alert.get("endedAt") is not None):
            continue
        ident, title, url, price, stamp = (alert.get(key) for key in ("id", "title", "productUrl", "price", "detectedAt"))
        if not all(isinstance(field, str) and field for field in (ident, title, url, stamp)):
            continue
        if type(price) not in (int, float) or not isfinite(price) or price <= 0:
            continue
        try:
            parts = urlsplit(url)
            detected = datetime.fromisoformat(stamp)
            age = (checked - detected).total_seconds()
        except (ValueError, TypeError):
            continue
        if (parts.scheme == "https" and parts.netloc in {"www.pokemoncenter.com", "pokemoncenter.com"}
                and parts.path.startswith("/product/") and 0 <= age <= 300):
            verified_alerts.append((ident, title, url, price, detected.isoformat()))
    return verified_alerts
