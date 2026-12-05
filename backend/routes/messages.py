"""messages.py — inbox, sending, drafts, folders, search and attachments."""
import io
import re
import uuid
from datetime import datetime, timedelta, timezone

from gridfs.errors import NoFile

from flask import Blueprint, current_app, g, jsonify, request, send_file, send_from_directory
from pymongo import DESCENDING
from werkzeug.utils import secure_filename

import crypto
from config import Config
from database import addresses, attachment_files, domains, mailboxes, messages, users
from routes.domains import allowed_from_addresses
from push import notify, notify_new_mail
from email_service import ExternalSendError, external_sending_ready, send_external
from safety import check_message
from plans import is_premium, max_file_bytes, storage_limit_bytes, storage_used, verified_emails, verified_kind
from security import active_user_by_email, blocked_by, official_addresses, official_sender_name, team_members, is_expired, login_required, now_utc, parse_object_id, to_iso, usable

messages_bp = Blueprint("messages", __name__, url_prefix="/api")

FOLDERS = {"inbox", "sent", "drafts", "scheduled", "starred", "spam", "trash", "all"}
MAX_SCHEDULE_DAYS = 365
PAGE_SIZE = 20
MAX_RECIPIENTS = 20
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

# First bytes of real files, so a virus renamed to "photo.jpg" is rejected
FILE_SIGNATURES = {
    "jpg": [b"\xff\xd8\xff"],
    "jpeg": [b"\xff\xd8\xff"],
    "png": [b"\x89PNG\r\n\x1a\n"],
    "gif": [b"GIF87a", b"GIF89a"],
    "pdf": [b"%PDF"],
    "doc": [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"],
    "docx": [b"PK\x03\x04"],
}
MIME_TYPES = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif",
    "pdf": "application/pdf", "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
}


# ---------- Helpers ----------
def error(message, status=400):
    return jsonify({"error": message}), status


def make_snippet(body):
    return " ".join(body.split())[:120]


def make_search_text(from_email, to_emails, subject, body):
    return " ".join([from_email, " ".join(to_emails), subject, body]).lower()[:5000]


def parse_recipients(value):
    parts = [str(v) for v in value] if isinstance(value, list) else re.split(r"[,;\s]+", str(value))
    cleaned = []
    for part in parts:
        address = part.strip().lower()
        if address and address not in cleaned:
            cleaned.append(address)
    return cleaned


def find_entry(entry_id):
    """Find a mailbox entry that belongs to the logged-in user (or None)."""
    oid = parse_object_id(entry_id)
    if oid is None:
        return None
    return mailboxes.find_one({"_id": oid, "user_id": g.user["_id"]})


def list_item(entry):
    return {
        "id": str(entry["_id"]),
        "folder": entry["folder"],
        "from": entry["from_email"],
        "to": entry["to_emails"],
        "subject": entry["subject"],
        "snippet": entry["snippet"],
        "created_at": to_iso(entry["created_at"]),
        "is_read": entry["is_read"],
        "is_starred": entry["is_starred"],
        "has_attachments": entry["has_attachments"],
        "from_name": entry.get("from_name"),   # "Emma Clarke" (None = only the address is known)
        "scheduled_at": to_iso(entry.get("scheduled_at")),  # Scheduled folder: when it will be sent
    }


def with_badges(items):
    """Add "from_verified" ("premium" / "team") to list rows whose sender has the badge."""
    kinds = verified_emails(i["from"] for i in items)
    for i in items:
        i["from_verified"] = kinds.get((i["from"] or "").lower())
    return items


def delete_files(attachments):
    for attachment in attachments:
        try:
            if attachment.get("file_id"):
                attachment_files.delete(attachment["file_id"])  # stored in MongoDB (GridFS)
            elif attachment.get("stored_name"):
                # older attachments that were saved on disk before GridFS
                (Config.UPLOAD_DIR / attachment["stored_name"]).unlink(missing_ok=True)
        except Exception:
            current_app.logger.warning("Could not delete attachment %s", attachment.get("id"))

def delete_entry(entry):
    """Remove one user's copy. Delete the message itself when nobody has a copy left."""
    mailboxes.delete_one({"_id": entry["_id"]})
    if mailboxes.count_documents({"message_id": entry["message_id"]}, limit=1) == 0:
        # A reported email is kept until the admins have reviewed it
        message = messages.find_one_and_delete({"_id": entry["message_id"], "reported": {"$ne": True}})
        if message:
            delete_files(message.get("attachments", []))

# ---------- Attachments ----------
def file_content_matches(data, ext):
    head = data[:1024]
    if ext == "txt":
        return b"\x00" not in head  # text files have no zero bytes
    return any(head.startswith(sig) for sig in FILE_SIGNATURES.get(ext, []))


def save_attachments(files, max_bytes=None):
    files = [f for f in files if f and f.filename]
    if len(files) > Config.MAX_FILES:
        raise ValueError(f"You can attach up to {Config.MAX_FILES} files.")

    saved = []
    try:
        for file in files:
            raw_name = file.filename
            ext = raw_name.rsplit(".", 1)[1].lower() if "." in raw_name else ""
            if ext not in Config.ALLOWED_EXTENSIONS:
                raise ValueError(f'"{raw_name}" is not an allowed file type.')

            display_name = secure_filename(raw_name) or "attachment"
            if not display_name.lower().endswith("." + ext):
                display_name += "." + ext

            # Read at most the plan's limit + 1 byte, so a huge file is caught without loading all of it
            limit = max_bytes or Config.MAX_FILE_SIZE
            data = file.read(limit + 1)
            if len(data) > limit:
                mb = limit // (1024 * 1024)
                hint = " Premium allows 25 MB per file." if mb < 25 else ""
                raise ValueError(f'"{display_name}" is larger than {mb} MB.{hint}')
            if not file_content_matches(data, ext):
                raise ValueError(f'"{display_name}" does not look like a real .{ext} file.')

            file_id = attachment_files.put(data, filename=display_name, content_type=MIME_TYPES.get(ext))
            saved.append({
                "id": uuid.uuid4().hex, "file_id": file_id,
                "filename": display_name, "size": len(data), "ext": ext,
            })
    except ValueError:
        delete_files(saved)  # don't leave half-uploaded files behind
        raise
    return saved


@messages_bp.get("/attachments/<attachment_id>")
@login_required
def download_attachment(attachment_id):
    if not re.fullmatch(r"[0-9a-f]{32}", attachment_id):
        return error("File not found.", 404)
    message = messages.find_one({"attachments.id": attachment_id}, {"attachments": 1})
    # Only people who have this message in their own mailbox may download it
    if message is None or not mailboxes.find_one({"user_id": g.user["_id"], "message_id": message["_id"]}):
        return error("File not found.", 404)

    attachment = next(a for a in message["attachments"] if a["id"] == attachment_id)
    mimetype = MIME_TYPES.get(attachment["ext"], "application/octet-stream")

    if attachment.get("file_id"):
        try:
            stored = attachment_files.get(attachment["file_id"])
        except NoFile:
            return error("File not found.", 404)
        return send_file(
            io.BytesIO(stored.read()), mimetype=mimetype,
            as_attachment=True, download_name=attachment["filename"],
        )

    # Older attachments that were saved on disk
    return send_from_directory(
        Config.UPLOAD_DIR, attachment["stored_name"],
        as_attachment=True, download_name=attachment["filename"], mimetype=mimetype,
    )


# ---------- Listing and reading ----------
@messages_bp.get("/messages")
@login_required
def list_messages():
    folder = request.args.get("folder", "inbox")
    if folder not in FOLDERS:
        return error("Unknown folder.")
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1

    query = {"user_id": g.user["_id"]}
    if folder == "starred":
        query.update(is_starred=True, folder={"$ne": "trash"})
    elif folder == "all":
        query["folder"] = {"$ne": "trash"}
    else:
        query["folder"] = folder

    search = request.args.get("q", "").strip().lower()[:100]
    if search:
        # Emails saved before encryption still have a plain search_text (escape = treat as plain text)
        found_by = [{"search_text": {"$regex": re.escape(search)}}]
        tokens = crypto.query_tokens(search) if crypto.ENABLED else []
        if tokens:
            # Encrypted emails: every word typed must be in the blind index (HMAC-SHA-256 of each word)
            found_by.insert(0, {"search_tokens": {"$all": tokens}})
        query["$or"] = found_by

    total = mailboxes.count_documents(query)
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    cursor = (mailboxes.find(query)
              .sort("created_at", DESCENDING)
              .skip((page - 1) * PAGE_SIZE)
              .limit(PAGE_SIZE))

    return jsonify({
        "messages": with_badges([list_item(e) for e in cursor]),
        "page": page, "total_pages": total_pages, "total": total,
    })


@messages_bp.get("/messages/counts")
@login_required
def counts():
    uid = g.user["_id"]
    return jsonify({
        "inbox": mailboxes.count_documents({"user_id": uid, "folder": "inbox", "is_read": False}),
        "drafts": mailboxes.count_documents({"user_id": uid, "folder": "drafts"}),
        "scheduled": mailboxes.count_documents({"user_id": uid, "folder": "scheduled"}),
        "spam": mailboxes.count_documents({"user_id": uid, "folder": "spam", "is_read": False}),
    })


@messages_bp.get("/messages/<entry_id>")
@login_required
def get_message(entry_id):
    entry = find_entry(entry_id)
    message = messages.find_one({"_id": entry["message_id"]}) if entry else None
    if message is None:
        return error("Message not found.", 404)

    if not entry["is_read"]:
        mailboxes.update_one({"_id": entry["_id"]}, {"$set": {"is_read": True}})
        entry["is_read"] = True

    item = list_item(entry)
    item["body"] = message["body"]
    item["body_html"] = message.get("body_html")  # email design (already cleaned), or None
    item["body_css"] = message.get("body_css")    # its cleaned <style> rules (website only), or None
    # Forwarding: the person who wrote the email decides (compose switch)
    item["allow_forward"] = message.get("allow_forward", True)
    sender = (message.get("sender_email") or entry.get("from_email") or "").lower()
    item["sender_blocked"] = blocked_by(g.user, sender)
    item["can_report"] = (message.get("sender_id") != g.user["_id"]
                          and entry["folder"] not in ("sent", "drafts") and bool(sender))
    item["can_forward"] = (item["allow_forward"] or message.get("sender_id") == g.user["_id"]
                           or g.user.get("role") == "admin")  # the admin may forward anything
    # Verified badge next to a DoMailit sender's name (Premium or DoMailit team)
    sender_user = (users.find_one({"_id": message["sender_id"]}, {"premium_until": 1, "role": 1})
                   if message.get("sender_id") else None)
    item["from_verified"] = verified_emails([sender]).get(sender) or verified_kind(sender_user)
    item["attachments"] = [
        {"id": a["id"], "filename": a["filename"], "size": a["size"]}
        for a in message.get("attachments", [])
    ]
    return jsonify({"message": item})


@messages_bp.patch("/messages/<entry_id>")
@login_required
def update_message(entry_id):
    entry = find_entry(entry_id)
    if entry is None:
        return error("Message not found.", 404)

    data = request.get_json(silent=True) or {}
    action = str(data.get("action", ""))
    folder = entry["folder"]

    if action in ("cancel_schedule", "send_now", "reschedule"):
        return scheduled_action(entry, action, data)
    if action == "trash" and folder == "scheduled":
        if not cancel_scheduled(entry):
            return error("This email is being sent right now.", 409)
        folder = "drafts"  # restoring it from Trash brings it back as a draft, not scheduled

    if action == "star":
        change = {"is_starred": True}
    elif action == "unstar":
        change = {"is_starred": False}
    elif action == "read":
        change = {"is_read": True}
    elif action == "unread":
        change = {"is_read": False}
    elif action == "trash":
        if folder == "trash":
            return error("This message is already in trash.")
        change = {"folder": "trash", "previous_folder": folder}
    elif action == "restore":
        if folder != "trash":
            return error("Only messages in trash can be restored.")
        change = {"folder": entry.get("previous_folder") or "inbox"}
    elif action == "spam":
        if folder != "inbox":
            return error("Only inbox messages can be marked as spam.")
        change = {"folder": "spam"}
    elif action == "not_spam":
        if folder != "spam":
            return error("This message is not in spam.")
        change = {"folder": "inbox"}
    elif action == "delete_forever":
        if folder != "trash":
            return error("Move the message to trash first.")
        delete_entry(entry)
        return jsonify({"ok": True})
    else:
        return error("Unknown action.")

    mailboxes.update_one({"_id": entry["_id"]}, {"$set": change})
    return jsonify({"ok": True})


# ---------- Drafts ----------
@messages_bp.post("/drafts")
@login_required
def save_draft():
    data = request.get_json(silent=True) or {}
    me = g.user
    to_emails = parse_recipients(data.get("to", []))[:MAX_RECIPIENTS]
    subject = str(data.get("subject", ""))[:200]
    body = str(data.get("body", ""))[:20000]
    now = now_utc()

    fields = {
        "from_email": me["email"], "to_emails": to_emails, "subject": subject,
        "snippet": make_snippet(body),
        "search_text": make_search_text(me["email"], to_emails, subject, body),
        "has_attachments": False, "created_at": now,
    }

    draft_id = data.get("draft_id")
    if draft_id:
        entry = find_entry(draft_id)
        if entry is None or entry["folder"] != "drafts":
            return error("Draft not found.", 404)
        messages.update_one(
            {"_id": entry["message_id"]},
            {"$set": {"to_emails": to_emails, "subject": subject, "body": body, "created_at": now}},
        )
        mailboxes.update_one({"_id": entry["_id"]}, {"$set": fields})
        return jsonify({"draft_id": str(entry["_id"])})

    message_id = messages.insert_one({
        "sender_id": me["_id"], "sender_email": me["email"],
        "to_emails": to_emails, "recipient_ids": [],
        "subject": subject, "body": body, "attachments": [],
        "is_draft": True, "created_at": now,
    }).inserted_id
    entry_id = mailboxes.insert_one({
        "user_id": me["_id"], "message_id": message_id,
        "folder": "drafts", "is_read": True, "is_starred": False, **fields,
    }).inserted_id
    return jsonify({"draft_id": str(entry_id)}), 201
# ---------- Sending ----------
def resolve_recipients(to_emails):
    """Sort addresses into DoMailit mailboxes and outside addresses.
    Returns (internal {email: user}, external [emails], None)
    or (None, None, "error message")."""
    internal, external = {}, []
    for email in to_emails:
        domain = email.rsplit("@", 1)[1]

        team = team_members(email)  # support@ → every admin
        if team is not None:
            if not team:
                return None, None, f"No DoMailit mailbox found for {email}."
            for member in team:
                internal[f"{email}#{member['_id']}"] = member
            continue

        if domain == Config.MAIL_DOMAIN:
            # A normal DoMailit address, like nimra@domailit.com
            user = active_user_by_email(email)
        elif domains.find_one({"name": domain, "status": "verified"}):
            # A custom address on a verified customer domain, like info@nimranoor.site
            address = addresses.find_one({"email": email})
            user = users.find_one({"_id": address["user_id"], "status": "active"}) if address else None
        else:
            # Gmail, Outlook or any other provider
            external.append(email)
            continue

        if user is None or is_expired(user):
            return None, None, f"No DoMailit mailbox found for {email}."
        internal[email] = user
    return internal, external, None


@messages_bp.post("/messages/send")
@login_required
def send_message():
    me = g.user
    to_emails = parse_recipients(request.form.get("to", ""))
    subject = request.form.get("subject", "").strip()[:200]
    body = request.form.get("body", "")[:20000]
    from_email = request.form.get("from", me["email"]).strip().lower()

    # You may only send from your own addresses
    if from_email not in allowed_from_addresses(me):
        return error("You can't send from that address.")
    # Writing as the team (admins only): the name is the team's, not yours
    sender_name = official_sender_name(from_email) if from_email in official_addresses() \
        else (me.get("display_name") or None)

    if not to_emails:
        return error("Add at least one recipient.")
    if len(to_emails) > MAX_RECIPIENTS:
        return error(f"You can send to at most {MAX_RECIPIENTS} people at once.")
    invalid = [e for e in to_emails if not EMAIL_PATTERN.fullmatch(e)]
    if invalid:
        return error(f'"{invalid[0]}" is not a valid email address.')

    # Schedule send: deliver later (scheduled_send.py runs every minute)
    send_at, problem = parse_send_at(request.form.get("send_at"))
    if problem:
        return error(problem)

    # "Allow forwarding" switch in compose (on unless the sender turned it off)
    allow_forward = request.form.get("allow_forward", "1") not in ("0", "false", "off")

    # Forwarding someone else's email: only if its owner allowed it
    forward_of = request.form.get("forward_of")
    if forward_of:
        original_entry = find_entry(forward_of)
        original = messages.find_one({"_id": original_entry["message_id"]}) if original_entry else None
        if (original and original.get("allow_forward", True) is False
                and original.get("sender_id") != me["_id"] and me.get("role") != "admin"):
            return error("Forwarding has been disabled by the mail owner.", 403)

    found, external, problem = resolve_recipients(to_emails)
    if problem:
        return error(problem)

    if external:
        if not external_sending_ready():
            return error("Sending to outside addresses is not set up on this server.")
        if not from_email.endswith("@" + Config.MAIL_DOMAIN):
            return error(
                f"Outside addresses can only be emailed from your @{Config.MAIL_DOMAIN} address. "
                "Choose it in the From box."
            )

    # Two addresses can belong to the same person: give them only one copy
    recipients = list({u["_id"]: u for u in found.values()}.values())

    try:
        attachments = save_attachments(request.files.getlist("attachments"), max_file_bytes(me))
    except ValueError as exc:
        return error(str(exc))

    # Storage: does the sender's plan have room for this email?
    incoming = sum(a["size"] for a in attachments) + len(body.encode())
    if storage_used(me["_id"]) + incoming > storage_limit_bytes(me):
        delete_files(attachments)
        gb = storage_limit_bytes(me) // (1024 ** 3)
        more = (" Delete some emails or upgrade to Premium for 10 GB." if not is_premium(me)
                else " Delete some emails to make room.")
        return error(f"Your storage is full ({gb} GB).{more}", 403)

    if external and sum(a["size"] for a in attachments) > Config.MAX_EXTERNAL_ATTACHMENTS:
        delete_files(attachments)
        return error("Attachments to outside addresses can be at most 25 MB in total.")

    if send_at:
        return schedule_message(me, from_email, sender_name, to_emails, subject, body, attachments,
                                allow_forward, send_at)

    # 1) Outside addresses first. If the provider refuses, nothing is saved.
    external_id = None
    if external:
        try:
            files_for_provider = [
                (a["filename"], attachment_files.get(a["file_id"]).read()) for a in attachments
            ]
            external_id = send_external(from_email, sender_name or me["username"], external, subject, body, files_for_provider)
        except ExternalSendError as exc:
            delete_files(attachments)
            return error(f"Could not send to {', '.join(external)}: {exc}", 502)

    # 2) Save the message and give every DoMailit user their own copy
    now = now_utc()
    try:
        flagged_words = check_message(subject, body)
        message_id = messages.insert_one({
            "sender_id": me["_id"], "sender_email": from_email,
            "to_emails": to_emails, "recipient_ids": [u["_id"] for u in recipients],
            "external_recipients": external,
            "external_status": "accepted" if external else None,  # accepted by the provider, not yet "delivered"
            "external_id": external_id,
            "subject": subject, "body": body, "attachments": attachments,
            "is_draft": False, "created_at": now,
            "allow_forward": allow_forward,
            "flagged": bool(flagged_words),
            "flag_words": flagged_words,
        }).inserted_id

        shared = {
            "message_id": message_id, "from_email": from_email, "to_emails": to_emails,
            "from_name": sender_name,
            "subject": subject, "snippet": make_snippet(body),
            "search_text": make_search_text(from_email, to_emails, subject, body),
            "has_attachments": bool(attachments), "is_starred": False, "created_at": now,
        }
        entries = [{**shared, "user_id": me["_id"], "folder": "sent", "is_read": True}]
        for recipient in recipients:
            # Blocked senders land in Spam (Settings → Blocked addresses)
            folder = "spam" if blocked_by(recipient, from_email, me["email"]) else "inbox"
            entries.append({**shared, "user_id": recipient["_id"], "folder": folder, "is_read": False})
        inserted = mailboxes.insert_many(entries).inserted_ids
    except Exception:
        delete_files(attachments)
        raise

    # Phone / browser notifications for the people it was sent to
    for entry, entry_id in zip(entries[1:], inserted[1:]):
        if entry["user_id"] != me["_id"] and entry["folder"] == "inbox":
            notify_new_mail(entry["user_id"], entry_id, from_email, me.get("display_name"), subject)

    # If this was a draft, remove the draft now that it has been sent
    draft_id = request.form.get("draft_id")
    if draft_id:
        draft = find_entry(draft_id)
        if draft and draft["folder"] == "drafts":
            delete_entry(draft)

    if external:
        return jsonify({"message": "Message sent. The email provider accepted it for delivery."}), 201
    return jsonify({"message": "Message sent"}), 201

# ---------- Scheduled emails ----------
def parse_send_at(value):
    """(time in UTC, None), (None, None) when not scheduled, or (None, "error")."""
    if not value:
        return None, None
    try:
        when = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None, "Pick a valid date and time to send it."
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    now = now_utc()
    if when < now + timedelta(seconds=50):
        return None, "Pick a time at least a minute from now."
    if when > now + timedelta(days=MAX_SCHEDULE_DAYS):
        return None, "You can schedule an email up to a year ahead."
    return when.astimezone(timezone.utc), None


def schedule_message(me, from_email, sender_name, to_emails, subject, body, attachments, allow_forward, send_at):
    """Keep the email in the sender's Scheduled folder; nobody receives it yet."""
    now = now_utc()
    try:
        flagged_words = check_message(subject, body)
        message_id = messages.insert_one({
            "sender_id": me["_id"], "sender_email": from_email, "sender_name": sender_name,
            "to_emails": to_emails, "recipient_ids": [],
            "subject": subject, "body": body, "attachments": attachments,
            "is_draft": False, "created_at": now,
            "allow_forward": allow_forward,
            "flagged": bool(flagged_words), "flag_words": flagged_words,
            "status": "scheduled", "scheduled_at": send_at,
        }).inserted_id
        mailboxes.insert_one({
            "user_id": me["_id"], "message_id": message_id, "folder": "scheduled",
            "is_read": True, "is_starred": False,
            "from_email": from_email, "from_name": sender_name, "to_emails": to_emails,
            "subject": subject, "snippet": make_snippet(body),
            "search_text": make_search_text(from_email, to_emails, subject, body),
            "has_attachments": bool(attachments), "created_at": now, "scheduled_at": send_at,
        })
    except Exception:
        delete_files(attachments)
        raise

    draft_id = request.form.get("draft_id")
    if draft_id:
        draft = find_entry(draft_id)
        if draft and draft["folder"] == "drafts":
            delete_entry(draft)
    return jsonify({"message": "Scheduled", "scheduled_at": to_iso(send_at)}), 201


def cancel_scheduled(entry):
    """Stop a scheduled email: it becomes a draft. False if it's being sent right now."""
    stopped = messages.update_one({"_id": entry["message_id"], "status": "scheduled"},
                                  {"$set": {"status": "cancelled", "is_draft": True}})
    if not stopped.modified_count:
        return False
    mailboxes.update_one({"_id": entry["_id"]}, {"$set": {"folder": "drafts"}, "$unset": {"scheduled_at": ""}})
    return True


def scheduled_action(entry, action, data):
    if entry["folder"] != "scheduled":
        return error("This email isn't scheduled.")
    if action == "cancel_schedule":
        if not cancel_scheduled(entry):
            return error("This email is being sent right now.", 409)
        return jsonify({"ok": True, "message": "Schedule cancelled. The email is in Drafts."})
    if action == "reschedule":
        send_at, problem = parse_send_at(data.get("send_at"))
        if problem or not send_at:
            return error(problem or "Pick a date and time.")
        changed = messages.update_one({"_id": entry["message_id"], "status": "scheduled"},
                                      {"$set": {"scheduled_at": send_at}})
        if not changed.matched_count:
            return error("This email is being sent right now.", 409)
        mailboxes.update_one({"_id": entry["_id"]}, {"$set": {"scheduled_at": send_at}})
        return jsonify({"ok": True, "scheduled_at": to_iso(send_at)})
    # send_now
    ok, message = deliver_scheduled(entry["message_id"])
    if not ok:
        return error(message, 409)
    return jsonify({"ok": True, "message": message})


def deliver_scheduled(message_id):
    """Send one scheduled email now (scheduled_send.py, or "Send now").
    Returns (True, message) or (False, reason). If it can't be sent, it goes
    back to the sender's Drafts and they get an email saying why."""
    m = messages.find_one_and_update({"_id": message_id, "status": "scheduled"},
                                     {"$set": {"status": "sending"}})
    if m is None:
        return False, "This email isn't waiting to be sent."
    entry = mailboxes.find_one({"message_id": message_id, "user_id": m["sender_id"], "folder": "scheduled"})
    if entry is None:  # deleted or moved meanwhile
        messages.update_one({"_id": message_id}, {"$set": {"status": "cancelled", "is_draft": True}})
        return False, "This email was cancelled."
    sender = users.find_one({"_id": m["sender_id"]})

    def fail(reason):
        messages.update_one({"_id": message_id}, {"$set": {"status": "failed", "is_draft": True, "fail_reason": reason}})
        mailboxes.update_one({"_id": entry["_id"]}, {"$set": {"folder": "drafts"}, "$unset": {"scheduled_at": ""}})
        if usable(sender):
            try:
                from system_mail import deliver
                deliver([sender], f"alerts@{Config.MAIL_DOMAIN}", "DoMailit Alerts",
                        f"Not sent: {m.get('subject') or '(no subject)'}"[:200],
                        "\n".join(["Your scheduled email couldn't be sent.", "",
                                   f"Email:   {m.get('subject') or '(no subject)'}",
                                   f"To:      {', '.join(m.get('to_emails') or [])}",
                                   f"Reason:  {reason}", "",
                                   "It's waiting in your Drafts, so you can fix it and send it again."]),
                        via="scheduled", design="Alert")
            except Exception:
                pass
        return False, reason

    if not usable(sender):
        return fail("The account that scheduled it can no longer send email.")
    from_email = m["sender_email"]
    if from_email not in allowed_from_addresses(sender):
        return fail(f"You can no longer send from {from_email}.")
    to_emails = m.get("to_emails") or []
    found, external, problem = resolve_recipients(to_emails)
    if problem:
        return fail(problem)
    if external and (not external_sending_ready() or not from_email.endswith("@" + Config.MAIL_DOMAIN)):
        return fail("Outside addresses can't be emailed from this address.")
    recipients = list({u["_id"]: u for u in found.values()}.values())
    attachments = m.get("attachments") or []
    subject, body = m.get("subject") or "", m.get("body") or ""
    sender_name = m.get("sender_name")

    external_id = None
    if external:
        try:
            files = [(a["filename"], attachment_files.get(a["file_id"]).read()) for a in attachments]
            external_id = send_external(from_email, sender_name or sender["username"], external, subject, body, files)
        except ExternalSendError as exc:
            return fail(f"Could not send to {', '.join(external)}: {exc}")

    now = now_utc()
    messages.update_one({"_id": message_id}, {
        "$set": {"status": "sent", "created_at": now, "recipient_ids": [u["_id"] for u in recipients],
                 "external_recipients": external, "external_status": "accepted" if external else None,
                 "external_id": external_id},
        "$unset": {"scheduled_at": ""}})
    mailboxes.update_one({"_id": entry["_id"]}, {"$set": {"folder": "sent", "created_at": now},
                                                 "$unset": {"scheduled_at": ""}})
    shared = {
        "message_id": message_id, "from_email": from_email, "to_emails": to_emails, "from_name": sender_name,
        "subject": subject, "snippet": make_snippet(body),
        "search_text": make_search_text(from_email, to_emails, subject, body),
        "has_attachments": bool(attachments), "is_starred": False, "created_at": now,
    }
    entries = []
    for recipient in recipients:
        folder = "spam" if blocked_by(recipient, from_email, sender["email"]) else "inbox"
        entries.append({**shared, "user_id": recipient["_id"], "folder": folder, "is_read": False})
    if entries:
        inserted = mailboxes.insert_many(entries).inserted_ids
        for e, entry_id in zip(entries, inserted):
            if e["user_id"] != sender["_id"] and e["folder"] == "inbox":
                try:
                    notify_new_mail(e["user_id"], entry_id, from_email, sender.get("display_name"), subject)
                except Exception:
                    pass
    return True, "Message sent"


# ---------- Screenshot alert ----------
SCREENSHOT_HOW = {
    "printscreen": "pressed the Print Screen key on the website",
    "web-capture": "may have used a screen-capture tool on the website",
    "android": "took a screenshot in the Android app",
    "ios": "took a screenshot in the iPhone app",
}


@messages_bp.post("/messages/<entry_id>/screenshot")
@login_required
def report_screenshot(entry_id):
    """The website / app noticed a screenshot -> email the person who wrote it."""
    me = g.user
    entry = find_entry(entry_id)
    message = messages.find_one({"_id": entry["message_id"]}) if entry else None
    if message is None:
        return error("Message not found.", 404)

    owner_id = message.get("sender_id")
    if me.get("role") == "admin":
        return jsonify({"ok": True, "sent": False})  # the admin's screenshots don't send alerts
    if owner_id is None or owner_id == me["_id"]:
        return jsonify({"ok": True, "sent": False})  # outside sender, or my own email

    now = now_utc()
    last = entry.get("screenshot_alert_at")
    if last and (now - last).total_seconds() < 60:
        return jsonify({"ok": True, "sent": False})  # one alert per minute is enough
    mailboxes.update_one({"_id": entry["_id"]}, {"$set": {"screenshot_alert_at": now}})

    data = request.get_json(silent=True) or {}
    how = SCREENSHOT_HOW.get(str(data.get("method", "")), "took a screenshot")
    try:
        from routes.calls import local_time
        when = local_time(now)
    except Exception:
        when = now.isoformat()

    original_subject = message.get("subject") or "(no subject)"
    subject = f"Screenshot alert: {me['email']} captured \u201c{original_subject}\u201d"[:200]
    body = "\n".join([
        "Someone took a screenshot of your email.",
        "",
        f"Who:      {me['email']}",
        f"Email:    {original_subject}",
        f"When:     {when}",
        f"How:      {how}",
        "",
        "This email was created automatically by DoMailit.",
    ])
    alert_from = f"alerts@{Config.MAIL_DOMAIN}"
    alert_id = messages.insert_one({
        "sender_id": None, "sender_email": alert_from,
        "to_emails": [message.get("sender_email", "")], "recipient_ids": [owner_id],
        "subject": subject, "body": body, "attachments": [],
        "is_draft": False, "created_at": now, "screenshot_of": message["_id"],
        "flagged": False, "flag_words": [],
    }).inserted_id
    alert_entry = mailboxes.insert_one({
        "user_id": owner_id, "message_id": alert_id, "folder": "inbox",
        "is_read": False, "is_starred": False,
        "from_email": alert_from, "from_name": "DoMailit Alerts", "to_emails": [message.get("sender_email", "")],
        "subject": subject, "snippet": make_snippet(body),
        "search_text": make_search_text(alert_from, [me["email"]], subject, body),
        "has_attachments": False, "created_at": now,
    }).inserted_id
    notify([owner_id], "Screenshot alert", f"{me['email']} took a screenshot of \u201c{original_subject}\u201d",
           url=f"/inbox?open={alert_entry}", type_="alert", tag=f"alert-{alert_entry}", entry_id=str(alert_entry))
    return jsonify({"ok": True, "sent": True})


# ---------- Recent contacts (suggestions in the compose "To" box) ----------
CONTACT_SKIP = re.compile(r"^(calls|alerts|no-?reply|mailer-daemon|postmaster)@", re.I)


@messages_bp.get("/contacts")
@login_required
def recent_contacts():
    """Addresses YOU sent email to — the one used most recently first (like Gmail)."""
    me = g.user
    mine = {a.lower() for a in allowed_from_addresses(me)}
    seen = {}  # email -> last time you emailed it (dict keeps the order: newest first)
    entries = mailboxes.find({"user_id": me["_id"], "folder": "sent"}).sort("created_at", -1).limit(1000)
    for entry in entries:
        for email in entry.get("to_emails") or []:
            email = (email or "").strip().lower()
            if "@" not in email or email in mine or CONTACT_SKIP.match(email) or email in seen:
                continue
            seen[email] = entry.get("created_at")
            if len(seen) >= 200:
                break
    contacts = [{"email": e, "last": to_iso(t)} for e, t in seen.items()]
    return jsonify({"contacts": contacts})
