"""twofa.py — two-step verification (authenticator app codes).

Turning it on (Settings → Security):
    POST /api/auth/2fa/setup    {password}   → secret + QR code (not active yet)
    POST /api/auth/2fa/enable   {code}       → active; returns 10 backup codes (shown once)
    POST /api/auth/2fa/disable  {password, code}
    POST /api/auth/2fa/backup-codes {password} → 10 new backup codes
    GET  /api/auth/2fa                          → status

Logging in: POST /api/auth/login answers {"two_factor_required": true} for
these accounts; then POST /api/auth/login/2fa {code} finishes the login.
"""
import time

from flask import Blueprint, g, jsonify, request, session
from werkzeug.security import check_password_hash

import crypto
import qr
import totp
from config import Config
from database import users
from security import login_required, note_attempt, remember_session_version, now_utc, parse_object_id, rate_limited, usable

twofa_bp = Blueprint("twofa", __name__, url_prefix="/api/auth")

PENDING_LOGIN_SECONDS = 600     # time to type the code after the password
SETUP_SECONDS = 900             # time to scan the QR code and confirm
WRONG_CODE_LIMIT = 5            # wrong codes per account in 15 minutes


def error(message, status=400):
    return jsonify({"error": message}), status


def security_email(user, subject, lines):
    """Tell the owner (inbox + phone notification) that their sign-in settings changed."""
    try:
        from system_mail import deliver
        deliver([user], f"security@{Config.MAIL_DOMAIN}", "DoMailit Security", subject,
                "\n".join(lines + ["", "If this wasn't you, change your password right away and write to "
                                   f"support@{Config.MAIL_DOMAIN}."]), via="security", design="Security")
    except Exception:
        pass  # an email that fails never blocks the change itself


def verify_code(user, code):
    """Check an authenticator code or a backup code for this user.
    Returns "totp", "backup" or None. Uses up the code (it can't be used again)."""
    code = str(code or "").strip()
    secret = crypto.unseal(user.get("totp_secret") or "")
    if secret and not totp.looks_like_backup(code):
        step = totp.check(secret, code, user.get("totp_last_step"))
        if step is not None:
            users.update_one({"_id": user["_id"]}, {"$set": {"totp_last_step": step}})
            return "totp"
        return None
    if totp.looks_like_backup(code):
        hashed = totp.backup_hash(code)
        if hashed in (user.get("totp_backup_codes") or []):
            result = users.update_one({"_id": user["_id"], "totp_backup_codes": hashed},
                                      {"$pull": {"totp_backup_codes": hashed}})
            if getattr(result, "modified_count", 1):
                return "backup"
    return None


def password_ok(user, password):
    return bool(user.get("password_hash")) and check_password_hash(user["password_hash"], str(password or ""))


# ---------- Login, step 2 ----------
def start_pending_login(user, add):
    """Called by /api/auth/login when the password was right and the account has 2FA."""
    session["pending_2fa"] = {"uid": str(user["_id"]), "add": bool(add), "at": int(time.time())}
    return jsonify({"two_factor_required": True})


@twofa_bp.post("/login/2fa")
def login_second_step():
    from routes.auth import account_limit_reached, public_user, start_session  # avoid an import loop
    pending = session.get("pending_2fa") or {}
    if not pending or time.time() - pending.get("at", 0) > PENDING_LOGIN_SECONDS:
        session.pop("pending_2fa", None)
        return error("Your sign-in took too long. Please enter your password again.", 401)
    user = users.find_one({"_id": parse_object_id(pending.get("uid"))})
    if not usable(user) or not user.get("totp_enabled"):
        session.pop("pending_2fa", None)
        return error("Please log in again.", 401)

    key = "2fa-wrong:" + str(user["_id"])
    if rate_limited(key, WRONG_CODE_LIMIT, 900, record=False):
        return error("Too many wrong codes. Please wait 15 minutes and try again.", 429)
    kind = verify_code(user, (request.get_json(silent=True) or {}).get("code"))
    if kind is None:
        note_attempt(key, 900)
        return error("That code is wrong or has expired. Enter the 6-digit code from your authenticator app.", 401)

    data = {"add": True} if pending.get("add") else {}
    session.pop("pending_2fa", None)
    blocked = account_limit_reached(data, user)
    if blocked:
        return blocked
    start_session(user, add=bool(pending.get("add")))
    reply = {"user": public_user(user)}
    if kind == "backup":
        left = len((users.find_one({"_id": user["_id"]}, {"totp_backup_codes": 1}) or {}).get("totp_backup_codes") or [])
        reply["backup_codes_left"] = left
    return jsonify(reply)


# ---------- Settings ----------
@twofa_bp.get("/2fa")
@login_required
def status():
    u = g.user
    return jsonify({"enabled": bool(u.get("totp_enabled")),
                    "backup_codes_left": len(u.get("totp_backup_codes") or []),
                    "enabled_at": u["totp_enabled_at"].isoformat() if u.get("totp_enabled_at") else None})


@twofa_bp.post("/2fa/setup")
@login_required
def setup():
    u = g.user
    if u.get("totp_enabled"):
        return error("Two-step verification is already on.")
    if rate_limited("2fa-setup:" + str(u["_id"]), 10, 900):
        return error("Too many attempts. Please wait a few minutes.", 429)
    if not password_ok(u, (request.get_json(silent=True) or {}).get("password")):
        return error("Your password is wrong.", 403)
    secret = totp.new_secret()
    users.update_one({"_id": u["_id"]}, {"$set": {"totp_pending": crypto.seal(secret),
                                                   "totp_pending_at": now_utc()}})
    uri = totp.otpauth_uri(secret, u["email"])
    return jsonify({"secret": totp.pretty_secret(secret), "uri": uri, "qr_svg": qr.svg(uri)})


@twofa_bp.post("/2fa/enable")
@login_required
def enable():
    u = g.user
    pending = crypto.unseal(u.get("totp_pending") or "")
    started = u.get("totp_pending_at")
    if not pending or not started or (now_utc() - started).total_seconds() > SETUP_SECONDS:
        return error("The setup expired. Please start again.")
    key = "2fa-wrong:" + str(u["_id"])
    if rate_limited(key, WRONG_CODE_LIMIT, 900, record=False):
        return error("Too many wrong codes. Please wait 15 minutes and try again.", 429)
    step = totp.check(pending, (request.get_json(silent=True) or {}).get("code"))
    if step is None:
        note_attempt(key, 900)
        return error("That code doesn't match. Check the time on your phone and enter the newest code.")
    codes, hashes = totp.new_backup_codes()
    users.update_one({"_id": u["_id"]}, {
        "$set": {"totp_secret": crypto.seal(pending), "totp_enabled": True, "totp_enabled_at": now_utc(),
                 "totp_last_step": step, "totp_backup_codes": hashes},
        "$inc": {"session_version": 1},  # other devices must sign in again (now with the code)
        "$unset": {"totp_pending": "", "totp_pending_at": ""}})
    remember_session_version(users.find_one({"_id": u["_id"]}))  # this device stays signed in
    security_email(u, "Two-step verification is on", [
        f"Hi {u.get('display_name') or u['username']},",
        "",
        "Two-step verification was just turned on for your DoMailit account.",
        "From now on, signing in needs your password and a code from your authenticator app.",
        "Keep your backup codes somewhere safe: each one lets you in once if you lose your phone.",
    ])
    return jsonify({"ok": True, "backup_codes": codes})


@twofa_bp.post("/2fa/disable")
@login_required
def disable():
    u = g.user
    if not u.get("totp_enabled"):
        return error("Two-step verification is already off.")
    data = request.get_json(silent=True) or {}
    key = "2fa-wrong:" + str(u["_id"])
    if rate_limited(key, WRONG_CODE_LIMIT, 900, record=False):
        return error("Too many wrong codes. Please wait 15 minutes and try again.", 429)
    if not password_ok(u, data.get("password")):
        note_attempt(key, 900)
        return error("Your password is wrong.", 403)
    if verify_code(u, data.get("code")) is None:
        note_attempt(key, 900)
        return error("That code is wrong. Use your authenticator app or a backup code.")
    users.update_one({"_id": u["_id"]}, {"$unset": {
        "totp_secret": "", "totp_enabled": "", "totp_enabled_at": "", "totp_last_step": "", "totp_backup_codes": ""}})
    security_email(u, "Two-step verification is off", [
        f"Hi {u.get('display_name') or u['username']},",
        "",
        "Two-step verification was just turned off for your DoMailit account.",
        "Signing in now needs only your password. You can turn it back on in Settings → Security.",
    ])
    return jsonify({"ok": True})


@twofa_bp.post("/2fa/backup-codes")
@login_required
def new_backup_codes():
    u = g.user
    if not u.get("totp_enabled"):
        return error("Turn on two-step verification first.")
    if rate_limited("2fa-setup:" + str(u["_id"]), 10, 900):
        return error("Too many attempts. Please wait a few minutes.", 429)
    if not password_ok(u, (request.get_json(silent=True) or {}).get("password")):
        return error("Your password is wrong.", 403)
    codes, hashes = totp.new_backup_codes()
    users.update_one({"_id": u["_id"]}, {"$set": {"totp_backup_codes": hashes}})
    return jsonify({"backup_codes": codes})
