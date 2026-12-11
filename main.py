import datetime
import json
import re
import sqlite3
from decimal import Decimal
from zoneinfo import ZoneInfo

import requests
import streamlit as st

from msrp import compare
from monitor import CATEGORIES as SEALED_TYPES, database, sealed_category, smoke_catalog

EASTERN = ZoneInfo("America/New_York")

STORES = {"Smoke and Mirrors Hobby": "https://www.smokeandmirrorshobby.com"}

st.set_page_config(page_title="Pokémon Stock Monitor", page_icon="📦", layout="wide")
st.title("Pokémon Stock Monitor")
st.caption("Retailer-reported online inventory · English editions")
st.markdown("[Install the app or enable device alerts](/alerts/)")

msrp_only = st.checkbox("At or below verified MSRP only", value=False,
                        help="Compares USD item prices before shipping and tax. Listings without a verified reference price are hidden.")

MSRP_COLUMNS = {
    "MSRP": st.column_config.NumberColumn("US MSRP", format="$%.2f"),
    "MSRP source": st.column_config.LinkColumn("MSRP source", display_text="Distributor"),
}


def msrp_sort_key(row, price_column="Price"):
    status = row["Price check"]
    if status not in ("At or below MSRP", "Above MSRP"):
        return (2, Decimal(0))
    difference = Decimal(str(row[price_column])) - Decimal(str(row["MSRP"]))
    return (int(status == "Above MSRP"), abs(difference))


def eastern_time(value):
    if not value:
        return value
    timestamp = datetime.datetime.fromisoformat(value.removesuffix(" UTC"))
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=datetime.timezone.utc)
    return timestamp.astimezone(EASTERN).strftime("%Y-%m-%d %I:%M:%S %p %Z")


@st.fragment(run_every="30s")
def inventory(msrp_only):
    try:
        with database() as db:
            checks = [dict(row) for row in db.execute("SELECT * FROM retailer_checks")]
            products = [dict(row) for row in db.execute("""
                SELECT id AS ID, retailer AS Retailer,title AS Product,category AS Category,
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
                SELECT event_id AS Event,id AS ID, retailer AS Retailer,title AS Product,price AS Price,
                       currency AS Currency,quantity AS Quantity,
                       detected_at AS Detected,url AS URL
                FROM restocks WHERE event_id NOT IN (SELECT event_id FROM private_feed_events)
                ORDER BY event_id DESC LIMIT 100
            """)]
            usage = db.execute("""
                SELECT COUNT(*),SUM(credits),COUNT(*)-COUNT(credits) FROM api_usage
            """).fetchone()
    except (RuntimeError, sqlite3.Error):
        st.warning("Inventory storage is unavailable.")
        return

    products = [row for row in products if sealed_category(row["Product"], row.pop("ID"))]
    restocks = [row for row in restocks if sealed_category(row["Product"], row.pop("ID"))]
    for row in products:
        row["Checked"] = eastern_time(row["Checked"])
    for row in restocks:
        row["Detected"] = eastern_time(row["Detected"])
    for row in checks:
        row["checked_at"] = eastern_time(row["checked_at"])
    for row in products + restocks:
        row.update(compare(row["Product"], row["Price"], row["Currency"]))

    st.subheader("Live inventory")
    available = st.checkbox("In stock only")
    selected = st.multiselect("Retailers", sorted({row["Retailer"] for row in products}))
    shown = [row for row in products if (not available or row["Availability"] == "In stock")
             and (not selected or row["Retailer"] in selected)
             and (not msrp_only or row["Price check"] == "At or below MSRP")]
    shown.sort(key=lambda row: (*msrp_sort_key(row), row["Availability"] != "In stock"))
    links = {"URL": st.column_config.LinkColumn("Product link"), **MSRP_COLUMNS}
    if shown:
        st.dataframe(
            shown, hide_index=True, column_config=links,
            column_order=("Retailer", "Product", "Category", "Price", "MSRP", "Currency",
                          "Availability", "Quantity", "Checked", "API status", "URL",
                          "Price check", "MSRP source"),
        )
    else:
        st.info("No listings match your filters.")

    st.subheader("Restock notifications")
    if restocks:
        newest = restocks[0]["Event"]
        last_seen = st.session_state.get("last_restock_event")
        matching = [row for row in restocks if not msrp_only or row["Price check"] == "At or below MSRP"]
        new_events = [row for row in matching if last_seen is not None and row["Event"] > last_seen
                      and row["Price check"] == "At or below MSRP"]
        if new_events:
            message = (f"{new_events[0]['Retailer']}: {new_events[0]['Product']} is back in stock."
                       if len(new_events) == 1 else f"{len(new_events)} products are back in stock.")
            st.toast(message, icon="📦")
        st.session_state["last_restock_event"] = newest
        if matching:
            st.dataframe(
                sorted(matching, key=msrp_sort_key), hide_index=True, column_config={**links, "Event": None},
                column_order=("Retailer", "Product", "Price", "MSRP", "Currency", "Quantity",
                              "Detected", "URL", "Price check", "MSRP source"),
            )
        else:
            st.info("No restocks match the MSRP filter.")
    else:
        st.session_state.setdefault("last_restock_event", 0)
        st.info("No restocks detected yet. Alerts appear here after a verified out-of-stock item becomes available.")

    with st.expander("Monitor status and API credits", expanded=not bool(products)):
        st.dataframe(checks, hide_index=True)
        st.write(f"API requests **{usage[0]}** · Reported credits **{usage[1] or 0:.9g}** · "
                 f"Requests with no credit figure **{usage[2]}**")


inventory(msrp_only)

check_store = st.cache_data(ttl=300, show_spinner=False)(smoke_catalog)


if st.button("Refresh retailer checks"):
    st.cache_data.clear()

st.caption("Showing sealed Pokémon box products only. Singles, individual packs, grading, and accessories are excluded by default.")
selected_categories = st.multiselect("Box types", list(SEALED_TYPES), default=list(SEALED_TYPES))
search_text = st.text_input("Search set or product (optional)", placeholder="Prismatic Evolutions, 151, Surging Sparks...")
only_available = st.checkbox("Show retailer-reported available only", value=False)
for name, base in STORES.items():
    st.subheader(name)
    rows, error, checked = check_store(base)
    st.caption("Last checked: " + eastern_time(checked) + " · Source: public /products.json catalog (not checkout-confirmed)")
    if error:
        st.warning(error)
        continue
    filtered = [row for row in rows if row["Category"] in selected_categories and (not search_text or search_text.lower() in row["Product"].lower()) and (not only_available or row["Status"] == "Retailer reports available")]
    filtered = [
        {**row, **compare(row["Product"], row["Price (USD, if store uses USD)"], "USD")}
        for row in filtered
    ]
    filtered = [row for row in filtered if not msrp_only or row["Price check"] == "At or below MSRP"]
    filtered.sort(key=lambda row: (*msrp_sort_key(row, "Price (USD, if store uses USD)"),
                                   row["Status"] != "Retailer reports available"))
    if not rows:
        st.info("No matching sealed box products in the scanned catalog pages (up to 2,500 entries). This is not proof of no stock.")
    elif not filtered:
        st.info("No listings match your filters in the checked catalog.")
    else:
        st.dataframe(
            filtered, hide_index=True, use_container_width=True,
            column_config={**MSRP_COLUMNS, "Variant ID": None,
                           "Product URL": st.column_config.LinkColumn("Product link")},
            column_order=("Category", "Product", "Price (USD, if store uses USD)", "MSRP",
                          "Status", "Product URL", "Price check", "MSRP source"),
        )
st.divider()
st.subheader("Check an individual product right now")
product_url = st.text_input("Paste a product link from Smoke and Mirrors Hobby")
if st.button("Check product page now"):
    from urllib.parse import urlparse
    parsed = urlparse(product_url.strip())
    allowed = {urlparse(base).hostname for base in STORES.values()}
    if parsed.scheme != "https" or parsed.netloc not in allowed or not parsed.path.startswith("/products/"):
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
            st.caption("Fresh page request at " + eastern_time(datetime.datetime.now(datetime.timezone.utc).isoformat()) + ". Product page and catalog may share the same inventory backend; this is not independent physical-stock verification.")
        except requests.RequestException:
            st.warning("Product page check failed; stock UNKNOWN.")
st.divider()
st.caption("Availability is based on public product variant fields at check time and can change before checkout. A listing alone is not proof of stock. Restock notifications appear in the dashboard.")
