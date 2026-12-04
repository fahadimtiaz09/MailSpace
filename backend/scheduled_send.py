"""scheduled_send.py — sends scheduled emails when their time comes.

Runs every minute (cron, installed by deploy/update.sh). Each email is claimed
before sending, so even two runs at once never send it twice.

    python scheduled_send.py
"""
from database import messages
from routes.messages import deliver_scheduled
from security import now_utc


def run(limit=200):
    due = list(messages.find({"status": "scheduled", "scheduled_at": {"$lte": now_utc()}}, {"_id": 1})
               .sort("scheduled_at", 1).limit(limit))
    sent = failed = 0
    for m in due:
        ok, note = deliver_scheduled(m["_id"])
        if ok:
            sent += 1
        else:
            failed += 1
            print(f"  not sent {m['_id']}: {note}")
    return sent, failed


if __name__ == "__main__":
    sent, failed = run()
    if sent or failed:
        print(f"{now_utc():%Y-%m-%d %H:%M} scheduled emails: {sent} sent, {failed} not sent")
