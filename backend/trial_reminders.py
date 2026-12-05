"""trial_reminders.py — emails about the free month of Premium.

Runs once a day (cron, installed by deploy/update.sh):
  * 3 days before the free month ends: "Your free Premium ends on ..."
  * the day it has ended:              "Your free month has ended"
Each email is sent only once per account (flags on the user). Nothing is ever
charged automatically, and the emails say so.

    python trial_reminders.py            # send what is due
    python trial_reminders.py --dry-run  # only show who would get an email
"""
import sys
from datetime import timedelta

from database import users
from security import contact_address, now_utc
from system_mail import deliver

REMIND_DAYS_BEFORE = 3
PLAN_LINK = "https://domailit.com/settings.html#plan"


def date_text(when):
    return f"{when.day} {when.strftime('%B %Y')}"


def ending_soon_email(user):
    name = user.get("display_name") or user["username"]
    ends = date_text(user["premium_until"])
    subject = f"Your free Premium month ends on {ends}"
    body = "\n".join([
        f"Hi {name},",
        "",
        f"Your free month of DoMailit Premium ends on {ends}.",
        "",
        "Nothing will be charged: after that your account simply goes back to the Free plan,",
        "and all your emails stay where they are.",
        "",
        "Want to keep Premium? It's $1 a month with our launch offer (regular price $15),",
        "or $10 for a whole year. You also get the blue verified badge.",
        "",
        "  • Your own domain (up to 3, with 10 addresses each)",
        "  • 10 GB storage and 25 MB attachments",
        "  • 5 accounts signed in at once",
        "",
        f"Keep Premium: {PLAN_LINK}",
        "",
        "Thanks for trying DoMailit!",
        "The DoMailit team",
    ])
    return subject, body


def ended_email(user):
    name = user.get("display_name") or user["username"]
    subject = "Your free Premium month has ended"
    body = "\n".join([
        f"Hi {name},",
        "",
        "Your free month of DoMailit Premium has ended, and your account is now on the Free plan.",
        "Nothing was charged, and all your emails are still here.",
        "",
        "On Free you keep 1 GB storage, 10 MB attachments and 2 accounts signed in at once.",
        "Adding new domains needs Premium.",
        "",
        "You can switch Premium back on any time for $1 a month (launch offer, regular price $15)",
        f"or $10 a year: {PLAN_LINK}",
        "",
        "The DoMailit team",
    ])
    return subject, body


def run(dry_run=False, now=None):
    now = now or now_utc()
    base = {"premium_trial": True, "status": "active", "role": {"$ne": "admin"}}
    sent = {"soon": 0, "ended": 0}

    soon = users.find({**base, "trial_reminder_sent": {"$ne": True},
                       "premium_until": {"$gt": now, "$lte": now + timedelta(days=REMIND_DAYS_BEFORE)}})
    for user in list(soon):
        print(f"  ending soon → {user['email']} (ends {date_text(user['premium_until'])})")
        if not dry_run:
            # Mark first: if two runs overlap, nobody gets the email twice
            claimed = users.update_one({"_id": user["_id"], "trial_reminder_sent": {"$ne": True}},
                                       {"$set": {"trial_reminder_sent": True}})
            if claimed.modified_count:
                deliver([user], contact_address(), "DoMailit", *ending_soon_email(user), via="trial", design="Premium")
        sent["soon"] += 1

    ended = users.find({**base, "trial_end_sent": {"$ne": True},
                        "premium_until": {"$lte": now, "$gt": now - timedelta(days=7)}})
    for user in list(ended):
        print(f"  ended → {user['email']}")
        if not dry_run:
            claimed = users.update_one({"_id": user["_id"], "trial_end_sent": {"$ne": True}},
                                       {"$set": {"trial_end_sent": True, "trial_reminder_sent": True}})
            if claimed.modified_count:
                deliver([user], contact_address(), "DoMailit", *ended_email(user), via="trial", design="Your plan")
        sent["ended"] += 1
    return sent


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    print(("[dry run] " if dry else "") + f"Trial emails at {now_utc():%Y-%m-%d %H:%M} UTC")
    result = run(dry_run=dry)
    print(f"Done: {result['soon']} 'ends soon', {result['ended']} 'has ended'.")
