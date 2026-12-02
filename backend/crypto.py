"""crypto.py — email content is encrypted before it is saved in MongoDB.

How it works
------------
* AES-256-GCM (encryption): the subject, text, design (HTML) and file names of
  every email, and the attachment files themselves, are locked with a 256-bit
  key before they are written to the database. Only the server, which has the
  key, can unlock them. In the database they look like  "enc:v1:Qm9x...".
  GCM also detects tampering: a changed ciphertext fails to decrypt.

* HMAC-SHA-256 (search): encrypted text can't be searched, so for every word of
  an email we store a keyed hash ("blind index") in `search_tokens`. Searching
  for "invoice" hashes "invoice" the same way and looks for that hash.
  Word starts work too ("invo" finds "invoice"), because the first letters of
  each word are hashed as well. Hashes can't be turned back into words, and
  without the key nobody can make them.

* The key is NOT in the code or the database. It comes from the server
  setting DATA_ENCRYPTION_KEY (32 random bytes, base64). Two separate keys are
  derived from it with HKDF: one for encryption, one for search hashes.

* Without DATA_ENCRYPTION_KEY (e.g. on a developer laptop) nothing is
  encrypted and everything still works. Plain (old) values are always read
  normally, so encrypted and not-yet-encrypted emails can live side by side.
"""
import base64
import hashlib
import hmac
import logging
import os
import re

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

import config  # noqa: F401  (loads the .env file, so DATA_ENCRYPTION_KEY is set)

log = logging.getLogger("domailit.crypto")

PREFIX = "enc:v1:"                 # marks an encrypted text value
FILE_MAGIC = b"DMENC1\x00"          # marks an encrypted file (attachment)
UNREADABLE = "[encrypted - the server key does not match]"


def _derive(master, label):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"domailit", info=label).derive(master)


def _load_key():
    raw = os.getenv("DATA_ENCRYPTION_KEY", "").strip()
    if not raw:
        return None, None
    try:
        master = base64.b64decode(raw, validate=True)
    except Exception:
        raise RuntimeError("DATA_ENCRYPTION_KEY is not valid base64. Create one with: openssl rand -base64 32")
    if len(master) != 32:
        raise RuntimeError("DATA_ENCRYPTION_KEY must be 32 bytes (openssl rand -base64 32).")
    return AESGCM(_derive(master, b"domailit-encryption-v1")), _derive(master, b"domailit-search-v1")


_aes, _index_key = _load_key()
ENABLED = _aes is not None
_warned = False


def _cannot_read(exc=None):
    global _warned
    if not _warned:
        _warned = True
        log.error("Could not decrypt stored email data: DATA_ENCRYPTION_KEY is missing or different "
                  "from the key the data was encrypted with. (%s)", exc)


# ---------- Text ----------
def is_sealed(value):
    return isinstance(value, str) and value.startswith(PREFIX)


def seal(value):
    """Encrypt one text value (str). Anything else, or encryption off, is returned unchanged."""
    if not ENABLED or not isinstance(value, str) or value == "" or is_sealed(value):
        return value
    nonce = os.urandom(12)  # a new random number for every value: same text → different ciphertext
    data = _aes.encrypt(nonce, value.encode("utf-8"), None)
    return PREFIX + base64.b64encode(nonce + data).decode("ascii")


def unseal(value):
    """Decrypt one value made by seal(). Plain values are returned unchanged."""
    if not is_sealed(value):
        return value
    if not ENABLED:
        _cannot_read("no key")
        return UNREADABLE
    try:
        raw = base64.b64decode(value[len(PREFIX):])
        return _aes.decrypt(raw[:12], raw[12:], None).decode("utf-8")
    except Exception as exc:  # wrong key or changed data
        _cannot_read(exc)
        return UNREADABLE


def unseal_all(obj):
    """Decrypt every encrypted string anywhere inside a document (dicts and lists)."""
    if isinstance(obj, str):
        return unseal(obj)
    if isinstance(obj, dict):
        for k, v in obj.items():
            obj[k] = unseal_all(v)
        return obj
    if isinstance(obj, list):
        for i, v in enumerate(obj):
            obj[i] = unseal_all(v)
        return obj
    return obj


# ---------- Files ----------
def is_sealed_bytes(data):
    return isinstance(data, (bytes, bytearray)) and bytes(data[:len(FILE_MAGIC)]) == FILE_MAGIC


def seal_bytes(data):
    if not ENABLED or is_sealed_bytes(data):
        return data
    nonce = os.urandom(12)
    return FILE_MAGIC + nonce + _aes.encrypt(nonce, bytes(data), None)


def unseal_bytes(data):
    if not is_sealed_bytes(data):
        return data
    if not ENABLED:
        _cannot_read("no key")
        raise ValueError("This file is encrypted and the server has no key.")
    start = len(FILE_MAGIC)
    return _aes.decrypt(bytes(data[start:start + 12]), bytes(data[start + 12:]), None)


# ---------- Search (blind index) ----------
WORD = re.compile(r"[^\W_]+(?:[@.'+_-][^\W_]+)*", re.UNICODE)  # words; keeps "emma@domailit.com" whole too
MIN_PREFIX = 3      # "inv" finds "invoice"
MAX_PREFIX = 12     # longer words are matched on their first 12 letters
MAX_TOKENS = 800    # per email, so very long emails don't make huge index entries


def _words(text):
    """Words of a text, lower-case, in order, without repeats. An address also
    gives its parts: "emma.clarke@domailit.com" → that, "emma", "clarke", "domailit", "com"."""
    seen = []
    for match in WORD.finditer((text or "").lower()):
        whole = match.group(0)
        parts = [whole] + (re.split(r"[@.'+_-]+", whole) if re.search(r"[@.'+_-]", whole) else [])
        for w in parts:
            if w and w not in seen:
                seen.append(w)
    return seen


def _pieces(word):
    """What gets hashed for one word: the word itself if short, else its starts (3…12 letters)."""
    if len(word) < MIN_PREFIX:
        return [word]
    return [word[:n] for n in range(MIN_PREFIX, min(len(word), MAX_PREFIX) + 1)]


def _token(piece):
    """64-bit number from HMAC-SHA-256(key, piece). Small to store, practically never collides."""
    digest = hmac.new(_index_key, piece.encode("utf-8"), hashlib.sha256).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def search_tokens(text):
    """The blind index for one email (list of numbers)."""
    tokens = []
    seen = set()
    for word in _words(text):
        for piece in _pieces(word):
            t = _token(piece)
            if t not in seen:
                seen.add(t)
                tokens.append(t)
                if len(tokens) >= MAX_TOKENS:
                    return tokens
    return tokens


def query_tokens(search):
    """Hashes a search box text must ALL match. A word longer than 12 letters is
    matched on its first 12 (that's what was stored)."""
    tokens = []
    for word in _words(search):
        piece = word if len(word) < MIN_PREFIX else word[:MAX_PREFIX]
        t = _token(piece)
        if t not in tokens:
            tokens.append(t)
    return tokens
