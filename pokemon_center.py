"""Read stock from public US Pokémon Center product-page structured data."""

import json
import re

import requests

PRODUCTS = {
    "10-10438-111": "Pokémon Center Delta Reign Elite Trainer Box",
    "10-10439-109": "Pokémon Delta Reign Booster Bundle",
    "10-10446-120": "Pokémon Delta Reign Booster Box",
}


def read_offer(html):
    for block in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
                            html, re.I | re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        nodes = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
        for node in nodes:
            if not isinstance(node, dict) or node.get("@type") != "Product":
                continue
            offer = node.get("offers")
            if not isinstance(offer, dict) or offer.get("@type") != "Offer":
                continue
            status = str(offer.get("availability", "")).rsplit("/", 1)[-1]
            stock = {"InStock": True, "OutOfStock": False, "SoldOut": False}.get(status)
            if stock is not None:
                return node.get("name"), offer.get("price"), offer.get("priceCurrency"), stock
    return None


def check(sku):
    url = "https://www.pokemoncenter.com/product/" + sku
    try:
        response = requests.get(url, timeout=(5, 10), allow_redirects=False,
                                headers={"User-Agent": "PokemonStockMonitor/1.0"})
    except requests.RequestException:
        return None, "Connection failed"
    if response.status_code != 200:
        return None, f"HTTP {response.status_code}"
    offer = read_offer(response.text)
    return offer, "" if offer else "No explicit stock signal"
