"""encrypt_mail.py — one-time: encrypt the emails that were saved before encryption.

Run on the server (after DATA_ENCRYPTION_KEY is set), from the backend folder:

    python encrypt_mail.py --check     # only count what is still plain
    python encrypt_mail.py             # encrypt everything that is still plain
    python encrypt_mail.py --reindex   # rebuild every search index (after a domain move)

Safe to run again: anything already encrypted is skipped. New emails are
encrypted automatically by the app; this script is only for the old ones.
"""
import copy
import sys

import crypto
from database import attachment_files, mailboxes, messages, reports
from sealed import MAILBOX_FIELDS, MESSAGE_FIELDS, REPORT_FIELDS

RAW_MESSAGES = messages.raw      # the real collections: this script decides itself what to encrypt
RAW_MAILBOXES = mailboxes.raw
RAW_REPORTS = reports.raw
RAW_FILES = attachment_files.raw


def is_plain(value):
    if isinstance(value, str):
        return value != "" and not crypto.is_sealed(value)
    if isinstance(value, list):
        return any(is_plain(v) for v in value if isinstance(v, str))
    return False


def seal_value(value):
    if isinstance(value, list):
        return [crypto.seal(v) if isinstance(v, str) else v for v in value]
    return crypto.seal(value)


def plain_fields(doc, fields):
    return [f for f in fields if is_plain(doc.get(f))]


def mail_text(message, entry=None):
    """The same words the app indexes for a new email (see make_search_text)."""
    m = crypto.unseal_all(copy.deepcopy(message or {}))
    e = entry or {}
    parts = [e.get("from_email") or m.get("sender_email") or "",
             " ".join(e.get("to_emails") or m.get("to_emails") or []),
             crypto.unseal(e.get("subject")) or m.get("subject") or "",
             m.get("body") or ""]
    text = " ".join(parts).lower()[:5000]
    name = e.get("from_name") or m.get("sender_name")
    return text + (" " + name if name else "")


# ---------- Check ----------
def check():
    counts = {
        "messages with plain text": sum(1 for m in RAW_MESSAGES.find({}) if plain_fields(m, MESSAGE_FIELDS)
                                        or any(is_plain(a.get("filename")) for a in m.get("attachments") or [])),
        "inbox/sent entries with plain text": sum(1 for e in RAW_MAILBOXES.find({})
                                                  if plain_fields(e, MAILBOX_FIELDS) or "search_text" in e),
        "reports with plain text": sum(1 for r in RAW_REPORTS.find({}) if plain_fields(r, REPORT_FIELDS)),
        "attachment files not encrypted": sum(1 for _ in plain_files()),
        "inbox/sent entries without search index": sum(1 for e in RAW_MAILBOXES.find({}) if "search_tokens" not in e),
    }
    for name, n in counts.items():
        print(f"  {name}: {n}")
    return counts


def plain_files():
    """(message_id, attachment) for every attachment whose file is not encrypted yet."""
    for m in RAW_MESSAGES.find({"attachments.file_id": {"$exists": True}}, {"attachments": 1}):
        for a in m.get("attachments") or []:
            if not a.get("file_id"):
                continue
            try:
                data = RAW_FILES.get(a["file_id"]).read()
            except Exception:
                continue  # file already gone
            if not crypto.is_sealed_bytes(data):
                yield m["_id"], a, data


# ---------- Encrypt ----------
def encrypt_files():
    done = 0
    for message_id, a, data in list(plain_files()):
        old = RAW_FILES.get(a["file_id"])
        # New encrypted copy first, then point the email at it, then remove the plain one.
        new_id = RAW_FILES.put(crypto.seal_bytes(data), filename=crypto.seal(old.filename or "attachment"),
                               content_type=getattr(old, "content_type", None))
        result = RAW_MESSAGES.update_one({"_id": message_id, "attachments.file_id": a["file_id"]},
                                         {"$set": {"attachments.$.file_id": new_id}})
        if result.matched_count != 1:
            RAW_FILES.delete(new_id)   # the email changed meanwhile: keep the original file, try next time
            continue
        RAW_FILES.delete(a["file_id"])
        done += 1
    print(f"  attachment files encrypted: {done}")


def encrypt_messages():
    done = 0
    for m in RAW_MESSAGES.find({}):
        change = {f: seal_value(m[f]) for f in plain_fields(m, MESSAGE_FIELDS)}
        if is_plain(m.get("body")) and "body_size" not in m:
            change["body_size"] = len(m["body"].encode("utf-8"))
        if is_plain(m.get("subject")) or ("search_tokens" not in m and m.get("subject")):
            change["search_tokens"] = crypto.search_tokens(crypto.unseal(m.get("subject")) or "")
        files = m.get("attachments") or []
        if any(is_plain(a.get("filename")) for a in files):
            change["attachments"] = [{**a, "filename": crypto.seal(a.get("filename"))} for a in files]
        if change:
            RAW_MESSAGES.update_one({"_id": m["_id"]}, {"$set": change})
            done += 1
    print(f"  emails encrypted: {done}")


def encrypt_mailboxes(reindex=False):
    done = 0
    for e in RAW_MAILBOXES.find({}):
        change = {f: seal_value(e[f]) for f in plain_fields(e, MAILBOX_FIELDS)}
        update = {}
        if reindex or "search_tokens" not in e:
            if "search_text" in e and not reindex:
                text = e.get("search_text") or ""
            else:
                text = mail_text(RAW_MESSAGES.find_one({"_id": e["message_id"]}), e)
            change["search_tokens"] = crypto.search_tokens(text)
        if "search_text" in e:
            update["$unset"] = {"search_text": ""}   # the plain words are not kept
        if change:
            update["$set"] = change
        if update:
            RAW_MAILBOXES.update_one({"_id": e["_id"]}, update)
            done += 1
    print(f"  inbox/sent entries {'re-indexed' if reindex else 'encrypted'}: {done}")


def encrypt_reports():
    done = 0
    for r in RAW_REPORTS.find({}):
        change = {f: seal_value(r[f]) for f in plain_fields(r, REPORT_FIELDS)}
        if change:
            RAW_REPORTS.update_one({"_id": r["_id"]}, {"$set": change})
            done += 1
    print(f"  reports encrypted: {done}")


def main(args):
    if not crypto.ENABLED:
        print("DATA_ENCRYPTION_KEY is not set. Add it to the server settings first, then run this again.")
        return 1
    if "--check" in args:
        print("Still plain:")
        check()
        return 0
    if "--reindex" in args:
        print("Rebuilding the search index...")
        encrypt_mailboxes(reindex=True)
        return 0
    print("Encrypting old emails (AES-256-GCM)...")
    encrypt_files()
    encrypt_messages()
    encrypt_mailboxes()
    encrypt_reports()
    print("Done. Still plain:")
    left = check()
    return 0 if not any(left.values()) else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
