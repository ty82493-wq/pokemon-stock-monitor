import datetime
import requests
import streamlit as st

st.set_page_config(page_title="Pokémon Stock Monitor", page_icon="📦", layout="wide")
st.title("Pokémon Stock Monitor")
st.caption("Retailer-reported product availability, not a guaranteed checkout or local-store inventory confirmation.")

STORES = {
    "Smoke and Mirrors Hobby": "https://www.smokeandmirrorshobby.com",
    "Forge and Fire Gaming": "https://forgeandfiregaming.com",
    "GameNerdz": "https://www.gamenerdz.com",
}
KEYWORDS = ("pokemon", "pokémon", "booster", "elite trainer", "prismatic", "surging sparks", "151")
st.info("Amazon and Walmart do not have authorized inventory integrations connected. Their availability is not checked here.")
st.caption("Public Shopify catalog endpoints may be disabled or unsupported by some retailers. An inaccessible catalog means UNKNOWN, not sold out.")

@st.cache_data(ttl=300, show_spinner=False)
def check_store(base):
    url = base.rstrip("/") + "/products.json?limit=250"
    checked = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    try:
        response = requests.get(url, timeout=12, headers={"User-Agent": "PokemonStockMonitor/0.3 (catalog availability check)", "Accept": "application/json"})
        response.raise_for_status()
        products = response.json().get("products")
        if not isinstance(products, list):
            return [], "Unsupported catalog response", checked
        rows = []
        for product in products:
            title = str(product.get("title") or "")
            if not any(term in title.lower() for term in KEYWORDS):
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
                rows.append({"Product": name, "Price (USD, if store uses USD)": str(price) if price is not None else "Unknown", "Status": status, "Product URL": link})
        return rows, None, checked
    except (requests.RequestException, ValueError, TypeError):
        return [], "Catalog unavailable or unsupported; stock unknown", checked

if st.button("Refresh retailer checks"):
    st.cache_data.clear()

only_available = st.checkbox("Show retailer-reported available only", value=False)
for name, base in STORES.items():
    st.subheader(name)
    rows, error, checked = check_store(base)
    st.caption("Last checked: " + checked)
    if error:
        st.warning(error)
        continue
    filtered = [row for row in rows if not only_available or row["Status"] == "Retailer reports available"]
    if not rows:
        st.info("No matching Pokémon products in the first 250 catalog entries; inventory unknown.")
    elif not filtered:
        st.info("No retailer-reported available matches in the checked catalog.")
    else:
        st.dataframe(filtered, hide_index=True, use_container_width=True, column_config={"Product URL": st.column_config.LinkColumn("Product link")})
st.divider()
st.caption("Availability is based on public product variant fields at check time and can change before checkout. A listing alone is not proof of stock. No automated purchase or stock alert is enabled.")
