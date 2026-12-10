import os
import datetime
import json
import re
import requests
import streamlit as st

st.set_page_config(page_title="Pokémon Stock Monitor", page_icon="📦", layout="wide")
st.title("Pokémon Stock Monitor")
st.caption("Retailer-reported product availability, not a guaranteed checkout or local-store inventory confirmation.")

with st.expander("Scrapely connection test"):
    if st.button("Test API connection (free)"):
        key = os.environ.get("SCRAPELY_API_KEY")
        if not key:
            st.warning("API key not configured.")
        else:
            try:
                result = requests.get("https://api.scrapelyserp.com/v1/account", headers={"Authorization": "Bearer " + key}, timeout=20, allow_redirects=False)
                if result.status_code == 200:
                    st.success("Scrapely authentication successful.")
                else:
                    st.warning("Scrapely returned HTTP " + str(result.status_code))
            except requests.RequestException:
                st.warning("Connection failed.")
    if st.button("List supported retailer platforms (free)"):
        try:
            result = requests.get("https://api.scrapelyserp.com/v1/platforms", timeout=20)
            result.raise_for_status()
            st.json(result.json())
        except (requests.RequestException, ValueError):
            st.warning("Platform lookup failed.")

STORES = {
    "Smoke and Mirrors Hobby": "https://www.smokeandmirrorshobby.com",
}
SEALED_TYPES = {
    "Booster boxes": ("booster box", "booster display", "36 pack", "36-pack"),
    "Elite Trainer Boxes": ("elite trainer box", "etb"),
    "Collection / premium boxes": ("collection box", "premium collection", "ultra premium collection", "ultra-premium collection", "upc", "ex box", "v box"),
    "Booster bundles": ("booster bundle",),
    "Specialty boxes": ("mini tin display", "tin display", "build & battle box", "build and battle box", "anniversary", "celebration", "collector chest", "collection", "figure collection", "poster collection", "tech sticker collection", "surprise box", "battle stadium"),
}
EXCLUSIONS = ("single card", "singles", "graded", "psa ", "cgc ", "bgs ", "card sleeve", "toploader", "binder", "deck box", "empty box", "mystery box", "booster pack", "loose pack", "blister pack")
def sealed_category(title):
    lower = title.lower()
    if any(word in lower for word in EXCLUSIONS if word != "booster pack"):
        return None
    for category, patterns in SEALED_TYPES.items():
        if any(pattern in lower for pattern in patterns):
            return category
    return None

st.subheader("Background inventory monitor")
import threading
import time
@st.cache_resource
def monitor_state():
    state = {"rows": [], "errors": [], "updated": None, "credits": 0.0, "restocks": []}
    def worker():
        previous = {}
        while True:
            rows, errors = [], []
            key = os.environ.get("SCRAPELY_API_KEY")
            if key:
                for retailer in ("forgeandfiregaming", "gamenerdz", "amazon", "walmart", "target"):
                    try:
                        response = requests.get("https://api.scrapelyserp.com/v1/structured/" + retailer + "/search", headers={"Authorization": "Bearer " + key}, params={"query": "Pokemon booster box elite trainer box", "page": 1}, timeout=30, allow_redirects=False)
                        response.raise_for_status()
                        payload = response.json()
                        state["credits"] += float(payload.get("credits", 0))
                        for item in payload.get("data", {}).get("results", payload.get("results", [])):
                            title = str(item.get("title") or "")
                            category = sealed_category(title)
                            if not category or not re.search(r"pok[eé]mon", title, re.I):
                                continue
                            ident = (retailer, item.get("id"))
                            stock = item.get("in_stock", item.get("inStock"))
                            row = {"Retailer": retailer, "Product": title, "Price": item.get("price"), "Stock": "Available" if stock is True else "Unavailable" if stock is False else "Unknown", "URL": item.get("url")}
                            rows.append(row)
                            if previous.get(ident) is False and stock is True:
                                state["restocks"] = ([row] + state["restocks"])[:100]
                            if isinstance(stock, bool):
                                previous[ident] = stock
                    except Exception as exc:
                        errors.append(retailer + ": " + type(exc).__name__)
            else:
                errors.append("API key missing")
            state.update(rows=rows, errors=errors, updated=datetime.datetime.now(datetime.timezone.utc).isoformat())
            time.sleep(300)
    threading.Thread(target=worker, daemon=True).start()
    return state
if os.environ.get("ENABLE_BACKGROUND_MONITOR") == "1":
    state = monitor_state()
    st.caption("Five-minute search polling; starts when dashboard is first opened. Last completed: " + str(state["updated"]))
    st.caption("Credits used this process: " + str(state["credits"]))
    st.dataframe(state["rows"], hide_index=True)
    for error in state["errors"]:
        st.warning(error)
    st.write("Detected restocks (since process started)")
    st.dataframe(state["restocks"], hide_index=True)
else:
    st.info("Background monitoring disabled.")
st.subheader("Discover sealed Pokémon products")
@st.cache_data(ttl=300, show_spinner=False)
def discover_products(platform, query):
    response = requests.get("https://api.scrapelyserp.com/v1/structured/" + platform + "/search", headers={"Authorization": "Bearer " + os.environ["SCRAPELY_API_KEY"]}, params={"query": query, "page": 1}, timeout=30, allow_redirects=False)
    response.raise_for_status()
    payload = response.json()
    return payload.get("data", {}).get("results", payload.get("results", []))
if st.button("Discover products across all five Scrapely retailers (uses credits)"):
    if not os.environ.get("SCRAPELY_API_KEY"):
        st.warning("API key missing.")
    else:
        for retailer in ("forgeandfiregaming", "gamenerdz", "amazon", "walmart", "target"):
            found = {}
            try:
                for query in ("Pokemon booster box", "Pokemon elite trainer box", "Pokemon booster bundle", "Pokemon premium collection"):
                    for item in discover_products(retailer, query):
                        title = str(item.get("title") or "")
                        category = sealed_category(title)
                        if category and re.search(r"pok[eé]mon", title, re.I):
                            stock = item.get("in_stock")
                            found[item.get("id")] = {"Retailer": retailer, "ID": item.get("id"), "Product": title, "Category": category, "Price": item.get("price"), "Search availability": "Available" if stock is True else "Unavailable" if stock is False else "Unknown", "URL": item.get("url")}
                st.dataframe(list(found.values()), hide_index=True, column_config={"URL": st.column_config.LinkColumn("Product")})
            except (requests.RequestException, ValueError, TypeError):
                st.warning(retailer + ": discovery failed; stock unknown.")
st.caption("Discovery searches one page per query. Search results are not checkout-confirmed. Forge and Fire returns up to 12 matches per query; GameNerdz supports pagination.")
st.subheader("Scrapely product checks")
platform = st.selectbox("Retailer", ["forgeandfiregaming", "gamenerdz", "walmart", "target", "amazon"])
ids_text = st.text_area("Product IDs or retailer paths (one per line)", help="Forge and Fire: product URL path; Amazon: ASIN; Walmart: item ID; Target: TCIN. Use the retailer's product identifier.")
if st.button("Check inventory via Scrapely (uses credits)"):
    ids = list(dict.fromkeys(x.strip() for x in ids_text.splitlines() if x.strip()))
    key = os.environ.get("SCRAPELY_API_KEY")
    if not key or not ids or len(ids) > 10:
        st.warning("Configure the API key and enter 1–10 product identifiers.")
    else:
        try:
            response = requests.post("https://api.scrapelyserp.com/v1/products", headers={"Authorization": "Bearer " + key}, json={"platform": platform, "marketplace": "us", "ids": ids, **({"tier": "lite"} if platform == "amazon" else {})}, timeout=120, allow_redirects=False)
            if response.status_code != 200:
                st.warning("Scrapely HTTP " + str(response.status_code))
            else:
                data = response.json()
                rows = []
                for item in data.get("results", []):
                    price = item.get("price") or {}
                    availability = item.get("availability") or {}
                    stock = availability.get("inStock") if item.get("status") == "ok" else None
                    rows.append({"ID": item.get("id"), "Product": item.get("title"), "Price": price.get("amount"), "Stock": "In stock" if stock is True else "Out of stock" if stock is False else "Unknown", "Availability detail": availability.get("message"), "API status": item.get("status"), "Fetched at": item.get("fetchedAt")})
                st.dataframe(rows, hide_index=True)
                st.caption("Credits reported: " + str(data.get("credits", "unknown")))
        except (requests.RequestException, ValueError, TypeError):
            st.warning("API request failed; inventory unknown.")
st.caption("Manual product lookup only; no automatic polling. Pokémon Center paused.")
st.caption("Public Shopify catalog endpoints may be disabled or unsupported. Catalog availability alone is not verified stock. Use the product-page check below for a fresh second signal.")

@st.cache_data(ttl=300, show_spinner=False)
def check_store(base):
    url = base.rstrip("/") + "/products.json?limit=250"
    checked = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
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
            category = sealed_category(title)
            if not category or not re.search(r"pok[eé]mon", title + " " + str(product.get("tags", "")), re.I):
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
                handle = product.get("handle")
                link = base.rstrip("/") + "/products/" + str(handle) if handle else base
                rows.append({"Category": category, "Product": name, "Price (USD, if store uses USD)": str(price) if price is not None else "Unknown", "Status": status, "Product URL": link})
        if not rows:
            return [], "Catalog responded, but no matching sealed boxes were found; this does not mean out of stock", checked
        return rows, None, checked
    except (requests.RequestException, ValueError, TypeError):
        return [], "Catalog unavailable or unsupported; stock unknown", checked

if st.button("Refresh retailer checks"):
    st.cache_data.clear()

st.caption("Showing sealed Pokémon box products only. Singles, individual packs, grading, and accessories are excluded by default.")
selected_categories = st.multiselect("Box types", list(SEALED_TYPES), default=list(SEALED_TYPES))
search_text = st.text_input("Search set or product (optional)", placeholder="Prismatic Evolutions, 151, Surging Sparks...")
only_available = st.checkbox("Show retailer-reported available only", value=False)
for name, base in STORES.items():
    st.subheader(name)
    rows, error, checked = check_store(base)
    st.caption("Last checked: " + checked + " · Source: public /products.json catalog (not checkout-confirmed)")
    if error:
        st.warning(error)
        continue
    filtered = [row for row in rows if row["Category"] in selected_categories and (not search_text or search_text.lower() in row["Product"].lower()) and (not only_available or row["Status"] == "Retailer reports available")]
    if not rows:
        st.info("No matching sealed box products in the scanned catalog pages (up to 2,500 entries). This is not proof of no stock.")
    elif not filtered:
        st.info("No retailer-reported available matches in the checked catalog.")
    else:
        st.dataframe(filtered, hide_index=True, use_container_width=True, column_config={"Product URL": st.column_config.LinkColumn("Product link")})
st.divider()
st.subheader("Check an individual product right now")
product_url = st.text_input("Paste a product link from Smoke and Mirrors Hobby")
if st.button("Check product page now"):
    from urllib.parse import urlparse
    parsed = urlparse(product_url.strip())
    allowed = {urlparse(base).hostname for base in STORES.values()}
    if parsed.scheme != "https" or parsed.hostname not in allowed or not parsed.path.startswith("/products/"):
        st.error("Enter an HTTPS product link from one of the supported stores.")
    else:
        try:
            page = requests.get(product_url, timeout=12, allow_redirects=False, headers={"User-Agent": "Mozilla/5.0"})
            page.raise_for_status()
            html = page.text
            signals = set()
            for match in re.findall(r'<script[^>]*type=["\\\']application/ld\\+json["\\\'][^>]*>(.*?)</script>', html, flags=re.I | re.S):
                try:
                    blocks = json.loads(match)
                    blocks = blocks if isinstance(blocks, list) else [blocks]
                    for block in blocks:
                        if not isinstance(block, dict):
                            continue
                        offers = block.get("offers", [])
                        offers = offers if isinstance(offers, list) else [offers]
                        for offer in offers:
                            if isinstance(offer, dict):
                                availability = str(offer.get("availability", "")).lower()
                                if "instock" in availability:
                                    signals.add("in stock")
                                if "outofstock" in availability or "soldout" in availability:
                                    signals.add("out of stock")
                except (ValueError, TypeError):
                    pass
            if signals == {"in stock"}:
                st.success("Product page currently advertises IN STOCK. This is retailer-reported, not checkout-confirmed.")
            elif signals == {"out of stock"}:
                st.warning("Product page currently advertises OUT OF STOCK.")
            elif signals:
                st.warning("Conflicting availability signals on the product page; status UNKNOWN.")
            else:
                st.info("No machine-readable availability found on the product page; status UNKNOWN.")
            st.caption("Fresh page request at " + datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") + ". Product page and catalog may share the same inventory backend; this is not independent physical-stock verification.")
        except requests.RequestException:
            st.warning("Product page check failed; stock UNKNOWN.")
st.divider()
st.caption("Availability is based on public product variant fields at check time and can change before checkout. A listing alone is not proof of stock. No automated purchase or stock alert is enabled.")
