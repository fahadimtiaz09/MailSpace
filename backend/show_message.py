"""show_message.py — demo: one email as it is stored (encrypted) and as the app shows it.

For the ADMS viva / project report. Run on the server, from the backend folder,
with YOUR OWN test address (it shows the newest email that address sent):

    python show_message.py demo@domailit.com
"""
import copy
import sys

import crypto
from database import mailboxes, messages


def short(value, n=70):
    text = repr(value)
    return text if len(text) <= n else text[:n] + "...'"


def main(args):
    if not args:
        print(__doc__)
        return 1
    sender = args[0].strip().lower()
    stored = messages.raw.find_one({"sender_email": sender}, sort=[("created_at", -1)])
    if stored is None:
        print(f"No email sent by {sender} yet. Send one from the website first.")
        return 1
    shown = crypto.unseal_all(copy.deepcopy(stored))
    entry = mailboxes.raw.find_one({"message_id": stored["_id"]})

    print(f"Encryption: {'ON (AES-256-GCM)' if crypto.ENABLED else 'OFF'}")
    print(f"Email _id:  {stored['_id']}\n")
    print(f"{'field':<10} | {'stored in MongoDB':<74} | shown in DoMailit")
    print("-" * 130)
    for field in ("subject", "body"):
        print(f"{field:<10} | {short(stored.get(field)):<74} | {short(shown.get(field), 40)}")
    for a, b in zip(stored.get("attachments") or [], shown.get("attachments") or []):
        print(f"{'file name':<10} | {short(a.get('filename')):<74} | {short(b.get('filename'), 40)}")
    if entry:
        tokens = entry.get("search_tokens") or []
        print(f"\nsearch_tokens (HMAC-SHA-256 blind index): {len(tokens)} numbers, e.g. {tokens[:3]}")
        print("Plain words stored for search:", "none" if "search_text" not in entry else "yes (old email)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
