import datetime
import json
import re
import sqlite3

import requests
import streamlit as st

from monitor import CATEGORIES as SEALED_TYPES, database, sealed_category

STORES = {"Smoke and Mirrors Hobby": "https://www.smokeandmirrorshobby.com"}

st.set_page_config(page_title="Pokémon Stock Monitor", page_icon="📦", layout="wide")
st.title("Pokémon Stock Monitor")
st.caption("Retailer-reported online inventory · Pokémon Center paused")

@st.fragment(run_every="30s")
def inventory():
    try:
        with database() as db:
            checks = [dict(row) for row in db.execute("SELECT * FROM retailer_checks")]
            products = [dict(row) for row in db.execute("""
                SELECT retailer AS Retailer,title AS Product,category AS Category,
                       price AS Price,currency AS Currency,
                       CASE WHEN julianday('now')-julianday(checked_at) > 30.0/1440
                            THEN 'Stale'
                            WHEN stock=1 THEN 'In stock'
                            WHEN stock=0 THEN 'Out of stock'
                            ELSE 'Unknown' END AS Availability,
                       quantity AS Quantity,checked_at AS Checked,status AS 'API status',url AS URL
                FROM products WHERE status!='not_found' ORDER BY retailer,title
            """)]
            restocks = [dict(row) for row in db.execute("""
                SELECT retailer AS Retailer,title AS Product,price AS Price,
                       currency AS Currency,quantity AS Quantity,
                       detected_at AS Detected,url AS URL
                FROM restocks ORDER BY event_id DESC LIMIT 100
            """)]
            usage = db.execute("""
                SELECT COUNT(*),SUM(credits),COUNT(*)-COUNT(credits) FROM api_usage
            """).fetchone()
            balance = db.execute("""
                SELECT balance FROM api_usage WHERE balance IS NOT NULL
                ORDER BY rowid DESC LIMIT 1
            """).fetchone()
    except (RuntimeError, sqlite3.Error):
        st.warning("Inventory storage is unavailable.")
        return

    st.subheader("Live inventory")
    available = st.checkbox("In stock only")
    selected = st.multiselect("Scrapely retailers", sorted({row["Retailer"] for row in products}))
    shown = [row for row in products if (not available or row["Availability"] == "In stock")
             and (not selected or row["Retailer"] in selected)]
    links = {"URL": st.column_config.LinkColumn("Product link")}
    if shown:
        st.dataframe(shown, hide_index=True, column_config=links)
    else:
        st.info("No inventory matches yet.")

    st.subheader("Restock notifications")
    count = len(restocks)
    if count:
        st.dataframe(restocks, hide_index=True, column_config=links)
    else:
        st.info("No restocks detected yet. Alerts appear here after a verified out-of-stock item becomes available.")

    with st.expander("Monitor status and API credits", expanded=not bool(products)):
        st.dataframe(checks, hide_index=True)
        st.write(f"API requests **{usage[0]}** · Reported credits **{usage[1] or 0:.9g}** · "
                 f"Requests with no credit figure **{usage[2]}**")
        if balance:
            st.write(f"Latest reported remaining balance **{balance[0]:.9g} credits**")


inventory()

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
            category = sealed_category(title, str(product.get("tags", "")))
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
st.caption("Availability is based on public product variant fields at check time and can change before checkout. A listing alone is not proof of stock. Restock notifications appear in the dashboard.")
