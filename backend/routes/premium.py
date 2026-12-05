"""premium.py — DoMailit Premium: plan status and payment through Binance Pay.

How a purchase works
--------------------
1. Settings → "Upgrade" calls POST /api/premium/checkout {"period": "month"|"year"}.
   We create an order at Binance Pay and send the user to Binance's checkout page.
2. The user pays with their Binance account (USDT, no network fee).
3. Binance calls our webhook /api/premium/webhook, and the user is sent back to
   /settings.html?premium=<order no>, which calls POST /api/premium/confirm.
4. In both cases we ASK Binance for the order's status ourselves (order query,
   signed with our secret key). Only "PAID" turns Premium on, and each order
   is counted once. So a fake webhook can't give anyone Premium.

Settings on the server (/etc/domailit.env):
   BINANCE_PAY_API_KEY   Binance Pay merchant API key  (header BinancePay-Certificate-SN)
   BINANCE_PAY_SECRET    Binance Pay merchant secret key (signs every request)

Manual payments (no merchant account yet)
-----------------------------------------
While BINANCE_PAY_API_KEY / SECRET are not set but BINANCE_PAY_ID is:
1. Settings shows our Binance ID (Binance Pay → Send → Binance ID). The user sends $1 or $10 USDT from their
   Binance app and pastes the payment's Order ID: POST /api/premium/manual.
2. The team gets an email in DoMailit and checks the payment in the Binance app.
3. Admin console → Payments → Approve (Premium starts, the user gets an email
   from support@) or Reject (with a reason). Each Order ID can be used once.

   BINANCE_PAY_ID        our Binance ID (the number on the Binance profile) shown to users (/etc/domailit.env)
   frontend/binance-qr.svg  our Binance Pay → Receive QR code, shown next to the steps
                            (delete it, or replace it, if the Binance account changes)

Collection
----------
payments  {user_id, trade_no, period, days, amount, currency, status,
           prepay_id, checkout_url, created_at, paid_at, binance_status}
          status: created -> paid | failed
          manual payments: method "manual", order_id, status pending -> paid | rejected
"""
import hashlib
import hmac
import json
import re
import secrets
import string
import time
import urllib.error
import urllib.request

from flask import Blueprint, g, jsonify, request
from pymongo.errors import DuplicateKeyError

from config import Config
from database import payments, users
from plans import LIMITS, PRICES, extend_premium, plan_summary, storage_limit_bytes, storage_used
from security import (admin_required, contact_address, login_required, now_utc, parse_object_id,
                      rate_limited, team_members, to_iso)
from system_mail import deliver

premium_bp = Blueprint("premium", __name__, url_prefix="/api/premium")

BINANCE_HOST = "https://bpay.binanceapi.com"
TRADE_NO_CHARS = string.ascii_uppercase + string.digits


def error(message, status=400):
    return jsonify({"error": message}), status


def payments_ready():
    return bool(Config.BINANCE_PAY_API_KEY and Config.BINANCE_PAY_SECRET)


def manual_ready():
    return bool(Config.BINANCE_PAY_ID) and not payments_ready()


ORDER_ID_PATTERN = re.compile(r"[0-9A-Za-z]{6,40}")


def pending_manual(user_id):
    return payments.find_one({"user_id": user_id, "method": "manual", "status": "pending"})


def give_premium(user_id, days):
    user = users.find_one({"_id": user_id}, {"premium_until": 1, "premium_since": 1})
    if not user:
        return None
    new_until = extend_premium(user.get("premium_until"), days)
    users.update_one({"_id": user_id},
                     {"$set": {"premium_until": new_until, "premium_since": user.get("premium_since") or now_utc()},
                      "$unset": {"premium_trial": ""}})   # paid: no longer a trial
    return new_until


def from_support(user_id, subject, body):
    """An email from support@ (verified) into this user's DoMailit inbox."""
    user = users.find_one({"_id": user_id}, {"email": 1})
    if user:
        deliver([user], contact_address(), "DoMailit", subject, body, via="premium", design="Premium")


# ---------- Binance Pay API ----------

def binance_call(path, body):
    """POST a signed request to Binance Pay. Returns the parsed reply (dict)."""
    payload = json.dumps(body, separators=(",", ":"))
    timestamp = str(int(time.time() * 1000))
    nonce = "".join(secrets.choice(string.ascii_letters) for _ in range(32))
    to_sign = f"{timestamp}\n{nonce}\n{payload}\n".encode()
    signature = hmac.new(Config.BINANCE_PAY_SECRET.encode(), to_sign, hashlib.sha512).hexdigest().upper()
    req = urllib.request.Request(
        BINANCE_HOST + path, data=payload.encode(), method="POST",
        headers={
            "Content-Type": "application/json",
            "BinancePay-Timestamp": timestamp,
            "BinancePay-Nonce": nonce,
            "BinancePay-Certificate-SN": Config.BINANCE_PAY_API_KEY,
            "BinancePay-Signature": signature,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode() or "{}")
        except ValueError:
            return {"status": "FAIL", "errorMessage": f"HTTP {exc.code}"}
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return {"status": "FAIL", "errorMessage": str(exc)}


def binance_order_status(trade_no):
    """'PAID', 'INITIAL', 'PENDING', 'EXPIRED', … or None if Binance can't be asked."""
    reply = binance_call("/binancepay/openapi/v2/order/query", {"merchantTradeNo": trade_no})
    if reply.get("status") != "SUCCESS":
        return None
    return (reply.get("data") or {}).get("status")


# ---------- Turning Premium on ----------

def settle(payment):
    """Ask Binance about this order; if it's paid, give Premium (once). Returns the payment's status."""
    if payment["status"] == "paid":
        return "paid"
    remote = binance_order_status(payment["trade_no"])
    if remote is None:
        return payment["status"]
    if remote != "PAID":
        if remote in ("CANCELED", "EXPIRED", "ERROR"):
            payments.update_one({"_id": payment["_id"], "status": "created"},
                                {"$set": {"status": "failed", "binance_status": remote}})
            return "failed"
        return payment["status"]
    # Mark it paid exactly once, even if the webhook and the return page arrive together
    won = payments.find_one_and_update(
        {"_id": payment["_id"], "status": {"$ne": "paid"}},
        {"$set": {"status": "paid", "paid_at": now_utc(), "binance_status": "PAID"}},
    )
    if won:
        give_premium(payment["user_id"], payment["days"])
    return "paid"


# ---------- Endpoints ----------

@premium_bp.get("")
@login_required
def premium_status():
    me = g.user
    return jsonify({
        **plan_summary(me),
        "prices": PRICES,
        "plans": LIMITS,
        "storage": {"used": storage_used(me["_id"]), "limit": storage_limit_bytes(me)},
        "payments_ready": payments_ready(),
        "manual": {"ready": manual_ready(), "pay_id": Config.BINANCE_PAY_ID if manual_ready() else None,
                   "qr": "/binance-qr.svg" if manual_ready() and (Config.FRONTEND_DIR / "binance-qr.svg").is_file() else None},
        "pending": manual_view(pending_manual(me["_id"])),
        "last_rejected": manual_view(recent_rejection(me["_id"])),
    })


def manual_view(p):
    if not p:
        return None
    return {"id": str(p["_id"]), "period": p["period"], "amount": p["amount"], "order_id": p["order_id"],
            "status": p["status"], "created_at": to_iso(p.get("created_at")), "reason": p.get("reason")}


def recent_rejection(user_id):
    """The last manual payment, if it was rejected (so Settings can say why)."""
    last = payments.find_one({"user_id": user_id, "method": "manual"}, sort=[("created_at", -1)])
    return last if last and last["status"] == "rejected" else None


@premium_bp.post("/manual")
@login_required
def manual_payment():
    """The user paid our Binance ID by hand and sends us the Order ID to check."""
    if not manual_ready():
        return error("Payments are not set up yet. Please try again later.", 503)
    if rate_limited("manual:" + str(g.user["_id"]), 10, 3600):
        return error("Too many attempts. Please wait a little and try again.", 429)
    data = request.get_json(silent=True) or {}
    period = str(data.get("period", ""))
    price = PRICES.get(period)
    if not price:
        return error("Choose a monthly or yearly plan.")
    order_id = re.sub(r"\s+", "", str(data.get("order_id", "")))[:60]
    if not ORDER_ID_PATTERN.fullmatch(order_id):
        return error("Please paste the Order ID from your Binance payment (letters and numbers only).")
    if pending_manual(g.user["_id"]):
        return error("We're already checking a payment from you. You'll get an email as soon as it's done.", 409)
    trade_no = "MAN-" + order_id.upper()
    if payments.find_one({"trade_no": trade_no}, {"_id": 1}):
        return error("This Order ID was already used. Please check it and try again.", 409)
    try:
        payments.insert_one({
            "user_id": g.user["_id"], "method": "manual", "trade_no": trade_no,
            "order_id": order_id, "period": period, "days": price["days"], "amount": price["amount"],
            "currency": "USDT", "status": "pending", "created_at": now_utc(),
        })
    except DuplicateKeyError:
        return error("This Order ID was already used. Please check it and try again.", 409)

    team = team_members(contact_address()) or []
    me = g.user
    deliver(team, me["email"], me.get("display_name") or me["username"],
            f"Premium payment to check: {price['amount']} USDT ({price['label']})",
            f"{me['username']} ({me['email']}) says they paid {price['amount']} USDT for Premium ({price['label']}).\n\n"
            f"Binance Order ID: {order_id}\n\n"
            "Check it in the Binance app (Pay → History), then open Admin console → Payments to approve or reject it.",
            via="premium_manual", sender_id=me["_id"])
    return jsonify({"ok": True, "pending": manual_view(pending_manual(me["_id"]))})


# ---------- Admin: check manual payments ----------

@premium_bp.get("/admin/payments")
@admin_required
def admin_payments():
    status = request.args.get("status", "pending")
    query = {"method": "manual"}
    if status in ("pending", "paid", "rejected"):
        query["status"] = status
    rows = list(payments.find(query).sort("created_at", -1).limit(100))
    people = {u["_id"]: u for u in users.find({"_id": {"$in": [r["user_id"] for r in rows]}},
                                              {"username": 1, "email": 1, "premium_until": 1})}
    out = []
    for r in rows:
        u = people.get(r["user_id"], {})
        out.append({**manual_view(r), "username": u.get("username", "(deleted)"), "email": u.get("email", ""),
                    "decided_at": to_iso(r.get("decided_at")), "decided_by": r.get("decided_by")})
    return jsonify({"payments": out, "pending": payments.count_documents({"method": "manual", "status": "pending"})})


@premium_bp.post("/admin/payments/<payment_id>/approve")
@admin_required
def admin_approve(payment_id):
    pid = parse_object_id(payment_id)
    p = payments.find_one_and_update(
        {"_id": pid, "method": "manual", "status": "pending"},
        {"$set": {"status": "paid", "paid_at": now_utc(), "decided_at": now_utc(), "decided_by": g.user["username"]}},
    ) if pid else None
    if not p:
        return error("This payment was already handled, or it doesn't exist.", 404)
    until = give_premium(p["user_id"], p["days"])
    when = until.strftime("%d %B %Y") if until else ""
    from_support(p["user_id"], "Your DoMailit Premium is active",
                 "Thank you! We received your payment and DoMailit Premium is now active"
                 + (f" until {when}" if when else "") + ".\n\n"
                 "You now have your own domains, 25 MB attachments, 10 GB storage, up to 5 accounts at once "
                 "and the verified badge next to your name.\n\n"
                 "Nothing renews by itself. To add more time later, go to Settings → Plan.\n\n"
                 f"Binance Order ID: {p['order_id']}\n\nThe DoMailit team")
    return jsonify({"ok": True})


@premium_bp.post("/admin/payments/<payment_id>/reject")
@admin_required
def admin_reject(payment_id):
    pid = parse_object_id(payment_id)
    reason = " ".join(str((request.get_json(silent=True) or {}).get("reason", "")).split())[:300]
    if not reason:
        return error("Please write a short reason for the user.")
    p = payments.find_one_and_update(
        {"_id": pid, "method": "manual", "status": "pending"},
        {"$set": {"status": "rejected", "reason": reason, "decided_at": now_utc(), "decided_by": g.user["username"]}},
    ) if pid else None
    if not p:
        return error("This payment was already handled, or it doesn't exist.", 404)
    from_support(p["user_id"], "We couldn't confirm your Premium payment",
                 f"We couldn't find or confirm the Binance payment with Order ID {p['order_id']}.\n\n"
                 f"Reason: {reason}\n\n"
                 "If you think this is a mistake, just reply to this email and we'll look again.\n\nThe DoMailit team")
    return jsonify({"ok": True})


@premium_bp.post("/checkout")
@login_required
def checkout():
    if not payments_ready():
        return error("Payments are not set up yet. Please try again later.", 503)
    if rate_limited("checkout:" + str(g.user["_id"]), 10, 3600):
        return error("Too many attempts. Please wait a little and try again.", 429)
    period = str((request.get_json(silent=True) or {}).get("period", ""))
    price = PRICES.get(period)
    if not price:
        return error("Choose a monthly or yearly plan.")

    trade_no = "DM" + "".join(secrets.choice(TRADE_NO_CHARS) for _ in range(22))
    site = Config.SITE_URL.rstrip("/")
    body = {
        "env": {"terminalType": "WEB"},
        "merchantTradeNo": trade_no,
        "orderAmount": float(price["amount"]),
        "currency": "USDT",
        "goods": {
            "goodsType": "02",              # virtual goods
            "goodsCategory": "Z000",        # others
            "referenceGoodsId": "premium-" + period,
            "goodsName": "DoMailit Premium " + price["label"],
        },
        "returnUrl": f"{site}/settings.html?premium={trade_no}",
        "cancelUrl": f"{site}/settings.html?premium=cancelled",
        "webhookUrl": f"{site}/api/premium/webhook",
        "orderExpireTime": int(time.time() * 1000) + 60 * 60 * 1000,   # 1 hour
    }
    reply = binance_call("/binancepay/openapi/v2/order", body)
    data = reply.get("data") or {}
    if reply.get("status") != "SUCCESS" or not data.get("checkoutUrl"):
        return error("Binance Pay is not available right now. Please try again in a few minutes.", 502)

    payments.insert_one({
        "user_id": g.user["_id"], "trade_no": trade_no, "period": period, "days": price["days"],
        "amount": price["amount"], "currency": "USDT", "status": "created",
        "prepay_id": data.get("prepayId"), "checkout_url": data["checkoutUrl"],
        "created_at": now_utc(),
    })
    return jsonify({"checkout_url": data["checkoutUrl"], "trade_no": trade_no})


@premium_bp.post("/confirm")
@login_required
def confirm():
    trade_no = str((request.get_json(silent=True) or {}).get("trade_no", ""))[:40]
    payment = payments.find_one({"trade_no": trade_no, "user_id": g.user["_id"]})
    if not payment:
        return error("Payment not found.", 404)
    status = settle(payment)
    me = users.find_one({"_id": g.user["_id"]})
    return jsonify({"status": status, **plan_summary(me)})


@premium_bp.post("/webhook")
def webhook():
    """Binance tells us an order changed. We don't trust the message itself:
    settle() asks Binance directly before anything is turned on."""
    data = request.get_json(silent=True) or {}
    inner = data.get("data")
    if isinstance(inner, str):
        try:
            inner = json.loads(inner)
        except ValueError:
            inner = {}
    trade_no = str((inner or {}).get("merchantTradeNo", ""))[:40]
    payment = payments.find_one({"trade_no": trade_no}) if trade_no else None
    if payment:
        settle(payment)
    return jsonify({"returnCode": "SUCCESS", "returnMessage": None})


@premium_bp.get("/payments")
@login_required
def my_payments():
    rows = payments.find({"user_id": g.user["_id"], "status": "paid"}).sort("paid_at", -1).limit(24)
    return jsonify({"payments": [
        {"period": p["period"], "amount": p["amount"], "currency": p["currency"],
         "paid_at": to_iso(p.get("paid_at")), "trade_no": p["trade_no"]}
        for p in rows
    ]})


def init_premium_indexes():
    payments.create_index("trade_no", unique=True)
    payments.create_index([("user_id", 1), ("created_at", -1)])
