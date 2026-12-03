"""totp.py — two-step verification codes (the 6 digits in Google Authenticator).

Standard TOTP (RFC 6238): HMAC-SHA1 of the current 30-second step with a
secret shared once through a QR code. Works with Google Authenticator,
Microsoft Authenticator, Authy, 1Password, ...

The secret is stored encrypted (crypto.seal). Backup codes are stored only
as SHA-256 hashes; each one works once.
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

STEP = 30          # seconds per code
DIGITS = 6
WINDOW = 1         # also accept the code just before/after (phone clock a bit off)
BACKUP_COUNT = 10
BACKUP_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no 0/o, 1/l/i


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _key(secret):
    secret = secret.strip().replace(" ", "").upper()
    return base64.b32decode(secret + "=" * (-len(secret) % 8))


def code_at(secret, step):
    digest = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITS)
    return str(number).zfill(DIGITS)


def current_step(now=None):
    return int((now if now is not None else time.time()) // STEP)


def check(secret, code, last_step=None, now=None):
    """The time step the code belongs to, or None if wrong. A step that was
    already used (last_step) is refused, so a code can't be used twice."""
    code = "".join(ch for ch in str(code) if ch.isdigit())
    if len(code) != DIGITS:
        return None
    now_step = current_step(now)
    for step in range(now_step - WINDOW, now_step + WINDOW + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def otpauth_uri(secret, account):
    label = quote("DoMailit:" + account, safe=":@")
    return f"otpauth://totp/{label}?secret={secret}&issuer=DoMailit&algorithm=SHA1&digits={DIGITS}&period={STEP}"


def pretty_secret(secret):
    """ABCD EFGH IJKL ... easier to type by hand."""
    return " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))


# ---------- Backup codes ----------
def _clean_backup(code):
    return "".join(ch for ch in str(code).lower() if ch.isalnum())


def backup_hash(code):
    return hashlib.sha256(("domailit-backup:" + _clean_backup(code)).encode()).hexdigest()


def new_backup_codes():
    """(codes to show once, hashes to store)"""
    codes = []
    for _ in range(BACKUP_COUNT):
        raw = "".join(secrets.choice(BACKUP_ALPHABET) for _ in range(8))
        codes.append(raw[:4] + "-" + raw[4:])
    return codes, [backup_hash(c) for c in codes]


def looks_like_backup(code):
    return len(_clean_backup(code)) == 8 and not _clean_backup(code).isdigit()
