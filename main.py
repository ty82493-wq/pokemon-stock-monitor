from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from datetime import datetime, timezone
app = FastAPI(title="Pokémon Stock Monitor")
RETAILERS = ["Amazon", "Walmart", "Smoke and Mirrors Hobby", "Forge and Fire Gaming", "GameNerdz"]
@app.get("/health")
def health():
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()}
@app.get("/api/retailers")
def retailers():
    return {"retailers": [{"name": name, "inventory_status": "not_connected", "last_checked": None} for name in RETAILERS], "live": False}
@app.get("/", response_class=HTMLResponse)
def dashboard():
    cards = "".join(f"<article><h2>{name}</h2><p>Inventory feed not connected</p></article>" for name in RETAILERS)
    return f"""<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"><title>Pokémon Stock Monitor</title><style>body{{font-family:system-ui;background:#101827;color:white;margin:0;padding:32px}}main{{max-width:1000px;margin:auto}}section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:16px}}article{{background:#1d2b40;padding:20px;border-radius:14px}}p{{color:#f4c76b}}</style></head><body><main><h1>Pokémon Stock Monitor</h1><p>Dashboard online • Retailer integrations pending</p><section>{cards}</section></main></body></html>"""
