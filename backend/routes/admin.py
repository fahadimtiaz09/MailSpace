"""admin.py — platform admin console.
Admins can see all users and all mail. Opening a message's content is
recorded in the audit log (who, whose message, when, and why).

Account actions (each one is recorded in the audit log too):
  POST /api/admin/users/<id>/suspend    {reason}     stop the account (it can't log in or get mail)
  POST /api/admin/users/<id>/unsuspend               let it in again
  POST /api/admin/users/<id>/premium    {days}       give Premium for N days (0 = end Premium now)
  POST /api/admin/users/<id>/delete     {confirm}    delete it for good (type the username)
  POST /api/admin/users/bulk            {action: "delete"|"suspend", ids: [...], confirm: "DELETE", reason}
                                                     the same for many accounts at once (up to 100)
Other admins can't be suspended or deleted here, and an admin can't act on their own account."""
import io
import re

from flask import Blueprint, g, jsonify, request, send_file
from pymongo import DESCENDING

import crypto
from config import Config
from database import (addresses, attachment_files, audit_logs, domains,
                      mailboxes, messages, presence, users)
from plans import extend_premium, is_premium
from push import push_subscriptions
from security import admin_required, now_utc, parse_object_id, to_iso

admin_bp = Blueprint("admin", __name__, url_prefix="/api/admin")

PAGE_SIZE = 25
MIME_TYPES = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif",
    "pdf": "application/pdf", "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
}


def error(message, status=400):
    return jsonify({"error": message}), status


def snippet(body):
    return " ".join((body or "").split())[:160]


# ---------- Overview ----------
@admin_bp.get("/stats")
@admin_required
def stats():
    return jsonify({
        # Deleted accounts keep a small record (so nobody can take the address); they don't count
        "users": users.count_documents({"status": {"$ne": "deleted"}}),
        "admins": users.count_documents({"role": "admin", "status": {"$ne": "deleted"}}),
        "temporary": users.count_documents({"account_type": {"$ne": "regular"}, "status": {"$ne": "deleted"}}),
        "messages": messages.count_documents({"is_draft": {"$ne": True}}),
        "domains": domains.count_documents({"status": "verified"}),
        "addresses": addresses.count_documents({}),
        "reviews": audit_logs.count_documents({}),
        "flagged": messages.count_documents({"flagged": True}),
    })


# ---------- Users ----------
@admin_bp.get("/users")
@admin_required
def list_users():
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    q = request.args.get("q", "").strip().lower()[:100]

    # ?status= "" (everyone except deleted) | "suspended" | "deleted"
    status = request.args.get("status", "")
    query = {"status": status} if status in ("suspended", "deleted") else {"status": {"$ne": "deleted"}}
    if q:
        query["$or"] = [
            {"username": {"$regex": re.escape(q)}},
            {"email": {"$regex": re.escape(q)}},
        ]

    total = users.count_documents(query)
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    cursor = (users.find(query, {"password_hash": 0})
              .sort("created_at", DESCENDING)
              .skip((page - 1) * PAGE_SIZE)
              .limit(PAGE_SIZE))

    rows = []
    for u in cursor:
        rows.append({
            "id": str(u["_id"]),
            "username": u["username"],
            "email": u["email"],
            "role": u.get("role", "user"),
            "account_type": u["account_type"],
            "status": u.get("status", "active"),
            "created_at": to_iso(u["created_at"]),
            "expires_at": to_iso(u.get("expires_at")),
            "inbox_count": mailboxes.count_documents({"user_id": u["_id"], "folder": "inbox"}),
            "plan": "premium" if is_premium(u) else "free",
            "premium_until": to_iso(u.get("premium_until")) if u.get("role") != "admin" else None,
            "suspended_reason": u.get("suspended_reason"),
            "is_me": u["_id"] == g.user["_id"],
        })
    return jsonify({"users": rows, "page": page, "total_pages": total_pages, "total": total})


# ---------- Messages (metadata only — no body yet) ----------
@admin_bp.get("/messages")
@admin_required
def list_all_messages():
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    q = request.args.get("q", "").strip().lower()[:100]
    user_id = parse_object_id(request.args.get("user_id", ""))

    query = {"is_draft": {"$ne": True}}
    if request.args.get("flagged") == "1":
        query["flagged"] = True
    if user_id:
        query["$or"] = [{"sender_id": user_id}, {"recipient_ids": user_id}]
    if q:
        text = {"$regex": re.escape(q), "$options": "i"}
        # Subjects are encrypted: match them through the blind index (old plain subjects by text)
        by_subject = [{"subject": text}]
        tokens = crypto.query_tokens(q) if crypto.ENABLED else []
        if tokens:
            by_subject.append({"search_tokens": {"$all": tokens}})
        and_terms = [{"$or": [{"sender_email": text}, {"to_emails": text}] + by_subject}]
        if "$or" in query:
            query = {"$and": [{"is_draft": {"$ne": True}}, {"$or": query.pop("$or")}] + and_terms}
        else:
            query.update(and_terms[0])

    total = messages.count_documents(query)
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    cursor = (messages.find(query)
              .sort("created_at", DESCENDING)
              .skip((page - 1) * PAGE_SIZE)
              .limit(PAGE_SIZE))

    rows = []
    for m in cursor:
        files = m.get("attachments", [])
        rows.append({
            "id": str(m["_id"]),
            "from": m["sender_email"],
            "to": m.get("to_emails", []),
            "subject": m.get("subject", ""),
            "created_at": to_iso(m["created_at"]),
            "attachments": [{"filename": a["filename"], "size": a["size"]} for a in files],
            "has_attachments": bool(files),
            "external": bool(m.get("external_recipients")),
            "flagged": bool(m.get("flagged")),
            "flag_words": m.get("flag_words", []),
        })
    return jsonify({"messages": rows, "page": page, "total_pages": total_pages, "total": total})


# ---------- Open one message's content (LOGGED) ----------
@admin_bp.post("/messages/<message_id>/view")
@admin_required
def view_message(message_id):
    oid = parse_object_id(message_id)
    m = messages.find_one({"_id": oid}) if oid else None
    if m is None:
        return error("Message not found.", 404)

    reason = str((request.get_json(silent=True) or {}).get("reason", "")).strip()[:300]
    if len(reason) < 3:
        return error("Please give a short reason for opening this message.")

    # Record the review: who, whose message, when, why
    audit_logs.insert_one({
        "admin_id": g.user["_id"],
        "admin_email": g.user["email"],
        "action": "view_message",
        "message_id": m["_id"],
        "target_user_id": m["sender_id"],
        "target_email": m["sender_email"],
        "reason": reason,
        "created_at": now_utc(),
    })

    return jsonify({"message": {
        "id": str(m["_id"]),
        "from": m["sender_email"],
        "to": m.get("to_emails", []),
        "subject": m.get("subject", ""),
        "body": m.get("body", ""),
        "body_html": m.get("body_html"),
        "body_css": m.get("body_css"),
        "created_at": to_iso(m["created_at"]),
        "attachments": [
            {"id": a["id"], "filename": a["filename"], "size": a["size"]}
            for a in m.get("attachments", [])
        ],
    }})


# ---------- Download an attachment (LOGGED) ----------
@admin_bp.get("/attachments/<attachment_id>")
@admin_required
def download_attachment(attachment_id):
    m = messages.find_one({"attachments.id": attachment_id})
    if m is None:
        return error("File not found.", 404)
    a = next((x for x in m["attachments"] if x["id"] == attachment_id), None)
    if a is None or not a.get("file_id"):
        return error("File not found.", 404)

    audit_logs.insert_one({
        "admin_id": g.user["_id"],
        "admin_email": g.user["email"],
        "action": "download_attachment",
        "message_id": m["_id"],
        "target_user_id": m["sender_id"],
        "target_email": m["sender_email"],
        "reason": "attachment: " + a["filename"],
        "created_at": now_utc(),
    })

    stored = attachment_files.get(a["file_id"])
    return send_file(
        io.BytesIO(stored.read()),
        mimetype=MIME_TYPES.get(a["ext"], "application/octet-stream"),
        as_attachment=True, download_name=a["filename"],
    )


# ---------- Account actions ----------
def log_action(action, target, reason=""):
    audit_logs.insert_one({
        "admin_id": g.user["_id"], "admin_email": g.user["email"], "action": action,
        "target_user_id": target["_id"], "target_email": target["email"],
        "reason": reason, "created_at": now_utc(),
    })


def target_user(user_id, allow_admin=False):
    """(user, error_response) for an account an admin wants to change."""
    uid = parse_object_id(user_id)
    user = users.find_one({"_id": uid}) if uid else None
    if not user or user.get("status") == "deleted":
        return None, error("Account not found.", 404)
    if user["_id"] == g.user["_id"]:
        return None, error("You can't do this to your own account.", 409)
    if user.get("role") == "admin" and not allow_admin:
        return None, error("This is an admin account. Remove its admin role first (backend/make_admin.py).", 409)
    return user, None


@admin_bp.post("/users/<user_id>/suspend")
@admin_required
def suspend_user(user_id):
    user, problem = target_user(user_id)
    if problem:
        return problem
    reason = " ".join(str((request.get_json(silent=True) or {}).get("reason", "")).split())[:300]
    if len(reason) < 3:
        return error("Please write a short reason.")
    users.update_one({"_id": user["_id"]}, {"$set": {
        "status": "suspended", "suspended_reason": reason, "suspended_at": now_utc(),
        "suspended_by": g.user["username"]}})
    presence.delete_many({"user_id": user["_id"]})
    push_subscriptions.delete_many({"user_id": user["_id"]})
    log_action("suspend_user", user, reason)
    return jsonify({"ok": True})


@admin_bp.post("/users/<user_id>/unsuspend")
@admin_required
def unsuspend_user(user_id):
    user, problem = target_user(user_id)
    if problem:
        return problem
    if user.get("status") != "suspended":
        return error("This account is not suspended.", 409)
    users.update_one({"_id": user["_id"]}, {"$set": {"status": "active"},
                                            "$unset": {"suspended_reason": "", "suspended_at": "", "suspended_by": ""}})
    log_action("unsuspend_user", user)
    return jsonify({"ok": True})


@admin_bp.post("/users/<user_id>/premium")
@admin_required
def set_premium(user_id):
    user, problem = target_user(user_id)
    if problem:
        return problem
    try:
        days = int((request.get_json(silent=True) or {}).get("days", -1))
    except (TypeError, ValueError):
        days = -1
    if days < 0 or days > 3660:
        return error("Choose how many days (0 ends Premium).")
    if days == 0:
        users.update_one({"_id": user["_id"]}, {"$unset": {"premium_until": "", "premium_trial": ""}})
        log_action("end_premium", user)
        return jsonify({"ok": True, "premium_until": None})
    until = extend_premium(user.get("premium_until"), days)
    users.update_one({"_id": user["_id"]}, {"$set": {"premium_until": until,
                                                     "premium_since": user.get("premium_since") or now_utc()},
                                            "$unset": {"premium_trial": ""}})
    log_action("give_premium", user, f"{days} days")
    return jsonify({"ok": True, "premium_until": to_iso(until)})


@admin_bp.post("/users/<user_id>/delete")
@admin_required
def delete_user(user_id):
    from routes.profile import delete_account_data  # avoid an import loop
    user, problem = target_user(user_id)
    if problem:
        return problem
    confirm = str((request.get_json(silent=True) or {}).get("confirm", "")).strip().lower()
    if confirm != user["username"]:
        return error("Type the username exactly to confirm.")
    log_action("delete_user", user)
    delete_account_data(user)
    return jsonify({"ok": True})


BULK_LIMIT = 100


@admin_bp.post("/users/bulk")
@admin_required
def bulk_users():
    """Delete or suspend several accounts at once. Admin accounts, your own account
    and already deleted ones are skipped (and counted as skipped)."""
    from routes.profile import delete_account_data  # avoid an import loop
    data = request.get_json(silent=True) or {}
    action = data.get("action")
    if action not in ("delete", "suspend"):
        return error("Choose delete or suspend.")
    raw = data.get("ids")
    if not isinstance(raw, list) or not raw:
        return error("Select at least one account.")
    if len(raw) > BULK_LIMIT:
        return error(f"You can change at most {BULK_LIMIT} accounts at once.")
    ids = [i for i in (parse_object_id(str(x)) for x in raw) if i]
    reason = " ".join(str(data.get("reason", "")).split())[:300]
    if action == "delete" and str(data.get("confirm", "")).strip().upper() != "DELETE":
        return error("Type DELETE to confirm.")
    if action == "suspend" and len(reason) < 3:
        return error("Please write a short reason.")

    done, skipped = [], []
    for user in users.find({"_id": {"$in": ids}}):
        if user["_id"] == g.user["_id"] or user.get("role") == "admin" or user.get("status") == "deleted" \
                or (action == "suspend" and user.get("status") == "suspended"):
            skipped.append(user["username"])
            continue
        if action == "delete":
            log_action("delete_user", user, "bulk")
            delete_account_data(user)
        else:
            users.update_one({"_id": user["_id"]}, {"$set": {
                "status": "suspended", "suspended_reason": reason, "suspended_at": now_utc(),
                "suspended_by": g.user["username"]}})
            presence.delete_many({"user_id": user["_id"]})
            push_subscriptions.delete_many({"user_id": user["_id"]})
            log_action("suspend_user", user, reason)
        done.append(user["username"])
    return jsonify({"ok": True, "done": done, "skipped": skipped})


# ---------- Audit log ----------
@admin_bp.get("/audit")
@admin_required
def audit():
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    total = audit_logs.count_documents({})
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    cursor = (audit_logs.find({})
              .sort("created_at", DESCENDING)
              .skip((page - 1) * PAGE_SIZE)
              .limit(PAGE_SIZE))
    rows = [{
        "admin_email": r["admin_email"],
        "action": r["action"],
        "target_email": r.get("target_email", ""),
        "reason": r.get("reason", ""),
        "created_at": to_iso(r["created_at"]),
    } for r in cursor]
    return jsonify({"logs": rows, "page": page, "total_pages": total_pages, "total": total})