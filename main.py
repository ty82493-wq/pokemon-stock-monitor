import os, time
import requests
import streamlit as st

st.set_page_config(page_title="Pokémon Stock Monitor", page_icon="📦", layout="wide")
st.title("Pokémon Stock Monitor")
st.caption("Experimental public catalog lookup. Listings and stock are NOT verified live inventory.")

STORES = {
    "Smoke and Mirrors Hobby": "https://www.smokeandmirrorshobby.com",
    "Forge and Fire Gaming": "https://forgeandfiregaming.com",
    "GameNerdz": "https://www.gamenerdz.com",
}
st.write("Amazon and Walmart integrations are not connected yet.")

@st.cache_data(ttl=300, show_spinner=False)
def check_catalog(base):
    url = base.rstrip("/") + "/products.json?limit=30"
    try:
        r = requests.get(url, timeout=9, headers={"User-Agent":"Mozilla/5.0 PokemonStockMonitor/0.2"})
        r.raise_for_status()
        data = r.json()
        products = data.get("products", [])
        if not isinstance(products, list):
            return [], "Catalog response format not supported"
        items = []
        for p in products:
            title = str(p.get("title", ""))
            if any(k in title.lower() for k in ("pokemon", "pokémon", "booster", "elite trainer", "prismatic")):
                handle = p.get("handle")
                items.append({"title":title, "url":base.rstrip("/") + "/products/" + str(handle) if handle else base})
        return items, None
    except Exception:
        return [], "Catalog inaccessible or unsupported; no inventory conclusion possible"

if st.button("Refresh catalog checks"):
    st.cache_data.clear()

for name, base in STORES.items():
    st.subheader(name)
    items, error = check_catalog(base)
    if error:
        st.warning(error)
    elif not items:
        st.info("No matching products found in the first 30 catalog items; stock unknown.")
    else:
        st.info("Catalog entries only. Availability and price are unverified.")
        for item in items:
            st.markdown(f"- [{item['title']}]({item['url']})")
st.divider()
st.caption("For confirmed stock alerts, integrate authorized retailer inventory APIs or validate individual product pages.")
