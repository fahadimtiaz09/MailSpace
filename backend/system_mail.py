"""system_mail.py — put an email straight into DoMailit inboxes (no outside sending).

Used for messages from DoMailit itself, e.g. "Your Premium is active" from
support@ (shown with the blue verified tick), and for telling the team about a
payment to check.
"""
from database import mailboxes, messages
from push import notify_new_mail
from security import now_utc


def deliver(recipients, from_email, from_name, subject, body, via, sender_id=None):
    """Deliver one message to each user in `recipients` (user documents)."""
    from routes.messages import make_search_text, make_snippet  # avoid an import loop
    recipients = [u for u in recipients if u]
    if not recipients:
        return
    now = now_utc()
    to_emails = [u["email"] for u in recipients]
    message_id = messages.insert_one({
        "sender_id": sender_id, "sender_email": from_email,
        "to_emails": to_emails, "recipient_ids": [u["_id"] for u in recipients],
        "subject": subject, "body": body, "attachments": [],
        "is_draft": False, "created_at": now, "flagged": False, "flag_words": [],
        "via": via,
    }).inserted_id
    entries = [{
        "user_id": u["_id"], "message_id": message_id, "folder": "inbox",
        "is_read": False, "is_starred": False,
        "from_email": from_email, "from_name": from_name, "to_emails": [u["email"]],
        "subject": subject, "snippet": make_snippet(body),
        "search_text": make_search_text(from_email, [u["email"]], subject, body + " " + from_name),
        "has_attachments": False, "created_at": now,
    } for u in recipients]
    for entry, entry_id in zip(entries, mailboxes.insert_many(entries).inserted_ids):
        try:
            notify_new_mail(entry["user_id"], entry_id, from_email, from_name, subject)
        except Exception:
            pass  # a failed phone notification never stops the email
