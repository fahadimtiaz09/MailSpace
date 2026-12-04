"""database.py — MongoDB connection, collections and indexes.

Collections (tables in MongoDB are called "collections"):

users      one document per account
           {_id, username, email, password_hash, account_type,
            created_at, expires_at, status}

messages   one document per email (the actual content, stored once)
           {_id, sender_id, sender_email, to_emails, recipient_ids,
            subject, body, attachments: [...], is_draft, created_at}

mailboxes  one document per USER per message: that user's own copy
           of folder / read / star state. If Ali deletes an email,
           Sara's copy is not affected.
           {_id, user_id, message_id, folder, previous_folder, is_read,
            is_starred, from_email, to_emails, subject, snippet,
            search_tokens, has_attachments, created_at}

Encryption at rest (crypto.py, sealed.py): subject, body, body_html, snippet,
attachment names and files are stored AES-256-GCM encrypted ("enc:v1:...").
search_tokens is an HMAC-SHA-256 blind index used for search. The wrappers
below encrypt on write and decrypt on read, so routes work with plain text.
"""
from pymongo import ASCENDING, DESCENDING, MongoClient
from gridfs import GridFS

from config import Config, check_config
from sealed import MAILBOX_FIELDS, MESSAGE_FIELDS, REPORT_FIELDS, SealedCollection, SealedFiles

check_config()

client = MongoClient(Config.MONGODB_URI, tz_aware=True, serverSelectionTimeoutMS=8000)
db = client[Config.MONGODB_DATABASE]

users = db["users"]
messages = SealedCollection(db["messages"], MESSAGE_FIELDS, "message")
mailboxes = SealedCollection(db["mailboxes"], MAILBOX_FIELDS, "mailbox")
domains = db["domains"]
addresses = db["addresses"]
presence = db["presence"]    # last time each user's website/app said "I'm online"
calls = db["calls"]          # voice calls (who, when, how long)
audit_logs = db["audit_logs"]  # record of every admin review of a user's mail
reports = SealedCollection(db["reports"], REPORT_FIELDS, "report")  # emails users reported to the admins (spam, scam, harassment)
payments = db["payments"]        # Premium purchases through Binance Pay
rate_limits = db["rate_limits"]  # recent login/sign-up attempts, shared by all server workers
# Attachment files are stored inside MongoDB (GridFS), because the online server's disk is temporary
attachment_files = SealedFiles(GridFS(db, collection="attachment_files"))  # files are stored encrypted


def init_indexes():
    # unique=True means MongoDB refuses a second user with the same name/email
    users.create_index("username", unique=True)
    users.create_index("email", unique=True)
    users.create_index("expires_at")
    # Addresses / usernames an account had before it was renamed (still delivered to it)
    users.create_index("old_emails", sparse=True)
    users.create_index("old_usernames", sparse=True)
    users.create_index("aliases", sparse=True)  # extra addresses, e.g. support@

    # Speed up "show my inbox, newest first" and "show my starred"
    mailboxes.create_index([("user_id", ASCENDING), ("folder", ASCENDING), ("created_at", DESCENDING)])
    mailboxes.create_index([("user_id", ASCENDING), ("is_starred", ASCENDING), ("created_at", DESCENDING)])
    mailboxes.create_index("message_id")
    # Search: the blind index (HMAC-SHA-256 of each word), only inside one user's mail
    mailboxes.create_index([("user_id", ASCENDING), ("search_tokens", ASCENDING)])

    messages.create_index("sender_id")
    messages.create_index("attachments.id")
    # Scheduled emails waiting to be sent (scheduled_send.py looks for the ones that are due)
    messages.create_index([("status", ASCENDING), ("scheduled_at", ASCENDING)],
                          partialFilterExpression={"status": "scheduled"})

    # A user can add a domain only once; a domain can be VERIFIED by only one account
    domains.create_index([("owner_id", ASCENDING), ("name", ASCENDING)], unique=True)
    domains.create_index("name", unique=True, partialFilterExpression={"status": "verified"})
    
    # Each custom address (like info@nimranoor.site) can exist only once
    addresses.create_index("email", unique=True)
    addresses.create_index("domain_id")
    addresses.create_index("user_id")
    
    # Who reviewed whose mail, when and why. Newest first per target user.
    audit_logs.create_index([("target_user_id", ASCENDING), ("created_at", DESCENDING)])
    audit_logs.create_index([("admin_id", ASCENDING), ("created_at", DESCENDING)])

    # Voice calls
    presence.create_index("user_id", unique=True)

    # Attempts disappear by themselves once their time window is over
    rate_limits.create_index("expires", expireAfterSeconds=0)
    rate_limits.create_index([("key", ASCENDING), ("at", ASCENDING)])
    calls.create_index([("callee_id", ASCENDING), ("status", ASCENDING)])
    calls.create_index([("caller_id", ASCENDING), ("status", ASCENDING)])


def ping():
    client.admin.command("ping")