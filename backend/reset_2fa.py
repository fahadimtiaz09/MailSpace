"""reset_2fa.py — turn off two-step verification for someone who lost their phone
AND their backup codes. Only do this after checking it's really the owner
(e.g. they write from their recovery email and answer their security question).

    cd /opt/domailit/backend
    /opt/domailit/venv/bin/python reset_2fa.py <username>
"""
import sys

from database import users


def main(args):
    if len(args) != 1:
        print(__doc__)
        return 1
    username = args[0].strip().lower()
    result = users.update_one({"username": username, "totp_enabled": True}, {"$unset": {
        "totp_secret": "", "totp_enabled": "", "totp_enabled_at": "", "totp_last_step": "",
        "totp_backup_codes": "", "totp_pending": "", "totp_pending_at": ""}})
    if not result.matched_count:
        print(f"No account '{username}' with two-step verification on.")
        return 1
    print(f"Two-step verification is now OFF for {username}. They can log in with their password "
          "and turn it on again in Settings → Security.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
