# Pokémon Stock Monitor

The Railway service starts the Streamlit dashboard and polling worker together. The worker runs before any dashboard visit. Attach a Railway volume at /data. The app uses the Railway-provided mount path for SQLite inventory, restock notifications, and provider-reported credit usage.

Set SCRAPELY_API_KEY in Railway. ENABLE_BACKGROUND_MONITOR defaults to 1. MONITOR_INTERVAL_SECONDS defaults to 300. Forge and Fire Gaming and GameNerdz run first every cycle. Amazon, Walmart and Target run every third cycle. Discovery runs at startup and periodically thereafter. It uses separate box, ETB, booster-bundle and premium collection searches with up to five pages per query where supported. Forge and Fire supplies up to 12 matches per query and no next page. Smoke and Mirrors retains its direct catalog and individual product page checks. Pokémon Center is paused.

The worker batches product lookups and keeps retailer-reported prices, availability and quantities when supplied. Unknown responses preserve the last known stock state for transition detection. Restocks are delivered through the dashboard and persist across deployments. Credit reporting sums the provider's figures and counts requests without reported charges separately.
