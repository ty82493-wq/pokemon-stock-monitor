import base64
import hmac
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from flask import Flask, abort, request, send_from_directory
from py_vapid import Vapid, VapidException
from pywebpush import WebPushException, webpush
from waitress import serve

from monitor import database, english_edition
from msrp import compare

ALERT_TITLE = "NUKE ALERT"

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 4096
WEB = Path(__file__).parent / "web"
KEY_PATH = Path(os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or ".") / "push-vapid.pem"
SCHEMA = """
CREATE TABLE IF NOT EXISTS push_devices (
    endpoint TEXT PRIMARY KEY, subscription TEXT NOT NULL,
    last_event INTEGER NOT NULL, last_test INTEGER NOT NULL DEFAULT 0
);
"""


def load_key():
    if not KEY_PATH.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        temporary = KEY_PATH.with_suffix(".tmp")
        with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
            file.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
        temporary.replace(KEY_PATH)
    return serialization.load_pem_private_key(KEY_PATH.read_bytes(), password=None)


def send(subscription, payload):
    signer = Vapid.from_file(str(KEY_PATH))
    # RFC 8292 allows the HTTPS service URL as the VAPID contact.
    signer.conf["no-strict"] = True
    webpush(subscription_info=subscription, data=json.dumps(payload), ttl=600, timeout=10,
            vapid_private_key=signer,
            vapid_claims={"sub": "https://inventory-dashboard-production-84f8c7b1.up.railway.app/alerts/"})


def device_payload():
    body = request.get_json()
    code = os.environ.get("PUSH_ENROLLMENT_CODE")
    if not isinstance(body, dict) or not code or not isinstance(body.get("code"), str):
        abort(403)
    if not hmac.compare_digest(body["code"].encode(), code.encode()):
        abort(403)
    sub = body.get("subscription")
    if not isinstance(sub, dict) or not isinstance(sub.get("endpoint"), str):
        abort(400)
    endpoint = sub["endpoint"]
    try:
        url = urlsplit(endpoint)
    except ValueError:
        abort(400)
    host = url.hostname or ""
    if not (url.scheme == "https" and url.netloc == host and url.path.startswith("/") and (
            host in {"fcm.googleapis.com", "updates.push.services.mozilla.com"} or host.endswith(".push.apple.com"))):
        abort(400)
    keys = sub.get("keys")
    if not isinstance(keys, dict) or any(
        not isinstance(keys.get(name), str) or not re.fullmatch(r"[A-Za-z0-9_=-]{16,120}", keys[name])
        for name in ("p256dh", "auth")
    ):
        abort(400)
    return {"endpoint": endpoint, "keys": keys}


@app.get("/alerts/")
def index():
    return send_from_directory(WEB, "index.html")


@app.get("/alerts/<any(app.js,sw.js,icon.svg,manifest.webmanifest):asset>")
def assets(asset):
    return send_from_directory(WEB, asset)


@app.get("/alerts/key")
def public_key():
    raw = load_key().public_key().public_bytes(serialization.Encoding.X962,
                                               serialization.PublicFormat.UncompressedPoint)
    return {"key": base64.urlsafe_b64encode(raw).decode().rstrip("=")}


@app.post("/alerts/subscribe")
def subscribe():
    sub = device_payload()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT COUNT(*) FROM push_devices").fetchone()[0] >= 20 and not db.execute(
            "SELECT 1 FROM push_devices WHERE endpoint=?", (sub["endpoint"],)
        ).fetchone():
            abort(409)
        db.execute("""INSERT INTO push_devices(endpoint,subscription,last_event)
                      VALUES (?,?,(SELECT COALESCE(MAX(event_id),0) FROM restocks))
                      ON CONFLICT(endpoint) DO UPDATE SET subscription=excluded.subscription""",
                   (sub["endpoint"], json.dumps(sub)))
    return {"ok": True}


@app.post("/alerts/test")
def test():
    sub = device_payload()
    with database() as db:
        changed = db.execute("UPDATE push_devices SET last_test=? WHERE endpoint=? AND last_test<?",
                             (int(time.time()), sub["endpoint"], int(time.time()) - 30))
        if not changed.rowcount:
            abort(429)
    try:
        send(sub, {"id": "test", "title": ALERT_TITLE, "body": "Test alert. Your device can receive restocks.", "url": "/"})
    except (WebPushException, VapidException, ValueError, OSError) as exc:
        logging.warning("Test push failed: %s", type(exc).__name__)
        abort(502)
    return {"ok": True}


def deliver():
    with database() as db:
        devices = db.execute("SELECT * FROM push_devices").fetchall()
    for device in devices:
        endpoint = device["endpoint"]
        with database() as db:
            events = db.execute("SELECT * FROM restocks WHERE event_id>? ORDER BY event_id LIMIT 30",
                                (device["last_event"],)).fetchall()
        for event in events:
            price, currency = event["price"], event["currency"]
            qualifies = (
                english_edition(event["title"])
                and compare(event["title"], price, currency)["Price check"] == "At or below MSRP"
            )
            if qualifies:
                try:
                    send(json.loads(device["subscription"]), {
                        "id": str(event["event_id"]), "title": ALERT_TITLE,
                        "body": f"{event['retailer']} · {event['title']} · ${price:.2f}",
                        "url": event["url"] or "/",
                    })
                except WebPushException as exc:
                    if exc.response is not None and exc.response.status_code in (404, 410):
                        with database() as db:
                            db.execute("DELETE FROM push_devices WHERE endpoint=?", (endpoint,))
                    break
                except (ValueError, OSError):
                    break
            with database() as db:
                db.execute("UPDATE push_devices SET last_event=? WHERE endpoint=?",
                           (event["event_id"], endpoint))


def run_delivery():
    while True:
        try:
            deliver()
        except Exception as exc:
            logging.warning("Push delivery error: %s", type(exc).__name__)
        time.sleep(10)


if __name__ == "__main__":
    with database() as db:
        db.executescript(SCHEMA)
    load_key()
    threading.Thread(target=run_delivery, daemon=True).start()
    serve(app, host="127.0.0.1", port=8502)
