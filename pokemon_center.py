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
