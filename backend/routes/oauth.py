"""oauth.py — "Continue with DoMailit" (OAuth 2.0 + OpenID Connect provider).

Other websites and apps can let people sign in with their DoMailit account,
the same way "Continue with Google" works:

  1. The developer registers an app at /developers and gets a client_id
     (and a client_secret for apps with a server).
  2. Their "Continue with DoMailit" button opens /oauth/authorize.
  3. The person logs in to DoMailit (if needed) and presses Allow.
  4. DoMailit sends them back to the app with a one-time code.
  5. The app's server swaps the code at /oauth/token for an access token
     and an ID token, and reads the person's name/email from /oauth/userinfo.

Standards: OAuth 2.0 (RFC 6749), PKCE (RFC 7636, S256 only), OpenID Connect
Core + Discovery, token revocation (RFC 7009), issuer in the redirect (RFC 9207).

What an app can see (scopes the person approves):
  openid   a stable ID for the person, different for every app (pairwise),
           so two apps can't match up their users by it
  profile  name, username and profile picture
  email    their DoMailit address
Nothing else: never their mail, contacts, plan, or password.

Stored secrets are hashed: client secrets, codes and access tokens are kept
as SHA-256 hashes, so a database leak can't be used to sign in anywhere.
The ID-token signing key is stored encrypted (crypto.py) when encryption is on.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import timedelta
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from flask import Blueprint, current_app, g, jsonify, redirect, request, send_file, session
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError

import crypto
from config import Config
from database import attachment_files, db, users
from security import (is_expired, login_required, note_attempt, now_utc, parse_object_id,
                      rate_limited, session_still_valid, to_iso, usable)

oauth_bp = Blueprint("oauth", __name__)

oauth_clients = db["oauth_clients"]    # registered apps
oauth_requests = db["oauth_requests"]  # sign-in waiting on the Allow screen (10 min)
oauth_codes = db["oauth_codes"]        # one-time codes (10 min, one use)
oauth_tokens = db["oauth_tokens"]      # access tokens (1 hour)
oauth_grants = db["oauth_grants"]      # "this person allowed this app" (Settings → Connected apps)
oauth_keys = db["oauth_keys"]          # ID-token signing key + pairwise salt

SCOPES = {
    "openid": "Know who you are (a private ID just for this app)",
    "profile": "See your name and profile picture",
    "email": "See your DoMailit email address",
}
CODE_TTL = timedelta(minutes=10)
REQUEST_TTL = timedelta(minutes=10)
TOKEN_SECONDS = 3600
MAX_APPS = 10
MAX_REDIRECTS = 10
CLIENT_TYPES = ("confidential", "public")


def init_oauth_indexes():
    oauth_clients.create_index("client_id", unique=True)
    oauth_clients.create_index("owner_id")
    oauth_grants.create_index([("user_id", ASCENDING), ("client_id", ASCENDING)], unique=True)
    oauth_grants.create_index("client_id")
    for coll in (oauth_requests, oauth_codes, oauth_tokens):
        coll.create_index("expires", expireAfterSeconds=0)  # MongoDB removes them when they run out
    oauth_tokens.create_index([("user_id", ASCENDING), ("client_id", ASCENDING)])
    oauth_tokens.create_index("code_id")


# ---------- small helpers ----------
def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def issuer():
    """https://domailit.com online; the local address while developing."""
    return Config.SITE_URL.rstrip("/") if Config.IS_PRODUCTION else request.url_root.rstrip("/")


def no_store(response, status=200):
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return response


def oauth_error(code, description, status=400, headers=None):
    response = no_store(jsonify({"error": code, "error_description": description}), status)
    for name, value in (headers or {}).items():
        response.headers[name] = value
    return response


def parse_scopes(text):
    return list(dict.fromkeys((text or "").split()))


def add_query(url, params):
    """url + ?a=b, keeping any query the app's redirect address already has."""
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True) + [(k, v) for k, v in params.items() if v is not None]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


LOOPBACK = {"localhost", "127.0.0.1", "[::1]"}


def valid_redirect_uri(uri):
    """Full https address (http only for localhost while developing), no #fragment, no wildcards."""
    if not isinstance(uri, str) or len(uri) > 300 or any(c.isspace() for c in uri) or "*" in uri:
        return False
    parts = urlsplit(uri)
    if parts.fragment or "#" in uri or not parts.hostname or parts.username or parts.password:
        return False
    host = parts.netloc.split(":")[0].lower() if not parts.netloc.startswith("[") else parts.netloc.split("]")[0] + "]"
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and host in LOOPBACK


def valid_website(url):
    if not isinstance(url, str) or len(url) > 200:
        return False
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.hostname) and "." in parts.hostname and not parts.username


# ---------- signing key + pairwise IDs ----------
_key_cache = {}


def _keys():
    """{"private": RSA key, "kid": id, "salt": bytes}. Made once, shared by every server worker."""
    if _key_cache:
        return _key_cache
    doc = oauth_keys.find_one({"_id": "signing"})
    if doc is None:
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()).decode()
        doc = {"_id": "signing", "kid": secrets.token_hex(8),
               "pem": crypto.seal(pem) if crypto.ENABLED else pem,
               "salt": crypto.seal(secrets.token_hex(32)) if crypto.ENABLED else secrets.token_hex(32),
               "created_at": now_utc()}
        try:
            oauth_keys.insert_one(doc)
        except DuplicateKeyError:  # another worker made it first: use theirs
            doc = oauth_keys.find_one({"_id": "signing"})
    pem = crypto.unseal(doc["pem"]) if crypto.is_sealed(doc["pem"]) else doc["pem"]
    salt = crypto.unseal(doc["salt"]) if crypto.is_sealed(doc["salt"]) else doc["salt"]
    if pem == crypto.UNREADABLE or salt == crypto.UNREADABLE:
        raise RuntimeError("The OAuth signing key can't be read (DATA_ENCRYPTION_KEY changed).")
    _key_cache.update(private=serialization.load_pem_private_key(pem.encode(), password=None),
                      kid=doc["kid"], salt=salt.encode())
    return _key_cache


def subject_for(user_id, client_id):
    """The person's ID for one app. Never changes for that app, differs between apps."""
    return hmac.new(_keys()["salt"], f"{client_id}:{user_id}".encode(), hashlib.sha256).hexdigest()[:32]


def sign_jwt(claims):
    keys = _keys()
    header = {"alg": "RS256", "typ": "JWT", "kid": keys["kid"]}
    signing_input = (b64url(json.dumps(header, separators=(",", ":")).encode()) + "."
                     + b64url(json.dumps(claims, separators=(",", ":")).encode()))
    signature = keys["private"].sign(signing_input.encode(), padding.PKCS1v15(), hashes.SHA256())
    return signing_input + "." + b64url(signature)


def picture_url(user):
    """A public link to the profile picture (the normal one needs a DoMailit login)."""
    if not user.get("avatar_file_id"):
        return None
    uid, version = str(user["_id"]), str(user.get("avatar_version", 0))
    sig = hmac.new(_keys()["salt"], f"pic:{uid}:{version}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{issuer()}/oauth/picture/{uid}/{version}/{sig}"


def claims_for(user, client_id, scopes):
    claims = {"sub": subject_for(user["_id"], client_id)}
    if "profile" in scopes:
        claims["name"] = user.get("display_name") or user["username"]
        claims["preferred_username"] = user["username"]
        picture = picture_url(user)
        if picture:
            claims["picture"] = picture
    if "email" in scopes:
        claims["email"] = user["email"]
        claims["email_verified"] = True  # it is their own DoMailit mailbox
    return claims


# ---------- clients ----------
def find_client(client_id):
    if not isinstance(client_id, str) or not re.fullmatch(r"dm_[a-f0-9]{24}", client_id):
        return None
    return oauth_clients.find_one({"client_id": client_id, "status": "active"})


def client_from_request():
    """The app calling /oauth/token or /oauth/revoke: (client, error_response)."""
    client_id, secret = request.form.get("client_id"), request.form.get("client_secret")
    auth = request.authorization
    if auth and auth.type == "basic":
        client_id, secret = auth.username, auth.password
    client = find_client(client_id)
    if client is None:
        return None, oauth_error("invalid_client", "Unknown client_id.", 401)
    if client["type"] == "confidential":
        if not secret or not hmac.compare_digest(sha256(secret), client["secret_hash"]):
            note_attempt(f"oauth-secret:{request.remote_addr}", 600)
            return None, oauth_error("invalid_client", "Wrong client_secret.", 401,
                                     {"WWW-Authenticate": 'Basic realm="DoMailit"'})
    return client, None


def session_user():
    """The account in use on this browser, or None (no 401 JSON — /oauth/authorize is a page)."""
    user_id = parse_object_id(session.get("user_id"))
    user = users.find_one({"_id": user_id}) if user_id else None
    if user is None or not usable(user) or not session_still_valid(user):
        return None
    return user


# ---------- error page (before we know the redirect address is safe) ----------
def error_page(message, status=400):
    safe = (message.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Sign-in problem · DoMailit</title><link rel="icon" href="/favicon.svg" type="image/svg+xml">
<script src="/theme.js"></script><link rel="stylesheet" href="/style.css"></head>
<body class="auth-page"><div class="auth-main" style="margin:auto"><main class="auth-card">
<h1>This sign-in link isn't working</h1><p class="muted">{safe}</p>
<p class="muted">If you clicked "Continue with DoMailit" on another website, please tell that website's team.</p>
<a class="btn btn-primary btn-block" href="/">Go to DoMailit</a></main></div></body></html>"""
    return no_store(current_app.response_class(html, mimetype="text/html"), status)


# ---------- discovery ----------
@oauth_bp.get("/.well-known/openid-configuration")
def discovery():
    base = issuer()
    return jsonify({
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "userinfo_endpoint": f"{base}/oauth/userinfo",
        "revocation_endpoint": f"{base}/oauth/revoke",
        "jwks_uri": f"{base}/oauth/jwks",
        "service_documentation": f"{base}/developers/docs",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code"],
        "subject_types_supported": ["pairwise"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "scopes_supported": list(SCOPES),
        "claims_supported": ["sub", "iss", "aud", "exp", "iat", "auth_time", "nonce", "name",
                             "preferred_username", "picture", "email", "email_verified"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post", "none"],
        "code_challenge_methods_supported": ["S256"],
        "prompt_values_supported": ["none", "consent"],
        "authorization_response_iss_parameter_supported": True,
    })


@oauth_bp.get("/oauth/jwks")
def jwks():
    public = _keys()["private"].public_key().public_numbers()
    n = public.n.to_bytes((public.n.bit_length() + 7) // 8, "big")
    e = public.e.to_bytes((public.e.bit_length() + 7) // 8, "big")
    response = jsonify({"keys": [{"kty": "RSA", "use": "sig", "alg": "RS256",
                                  "kid": _keys()["kid"], "n": b64url(n), "e": b64url(e)}]})
    response.headers["Cache-Control"] = "public, max-age=3600"
    return response


# ---------- step 1: the app sends the person here ----------
def issue_code(user, client, redirect_uri, scopes, args, redirect_given):
    code = secrets.token_urlsafe(32)
    oauth_codes.insert_one({
        "_id": sha256(code), "client_id": client["client_id"], "user_id": user["_id"],
        "redirect_uri": redirect_uri, "redirect_given": redirect_given, "scopes": scopes,
        "nonce": args.get("nonce"), "code_challenge": args.get("code_challenge"),
        "auth_time": int(session.get("login_at") or time.time()),
        "used": False, "expires": now_utc() + CODE_TTL,
    })
    oauth_grants.update_one(
        {"user_id": user["_id"], "client_id": client["client_id"]},
        {"$addToSet": {"scopes": {"$each": scopes}},
         "$set": {"last_used_at": now_utc()}, "$setOnInsert": {"created_at": now_utc()}},
        upsert=True)
    return redirect(add_query(redirect_uri, {"code": code, "state": args.get("state"), "iss": issuer()}))


@oauth_bp.get("/oauth/authorize")
def authorize():
    args = request.args
    client = find_client(args.get("client_id"))
    if client is None:
        return error_page("The app's client_id is missing or unknown, or the app was turned off.")
    redirect_uri = args.get("redirect_uri")
    redirect_given = bool(redirect_uri)
    if not redirect_uri and len(client["redirect_uris"]) == 1:
        redirect_uri = client["redirect_uris"][0]
    if redirect_uri not in client["redirect_uris"]:
        # Never send anyone to an address the developer didn't register (stops stolen codes)
        return error_page("The redirect_uri doesn't match any address registered for this app.")

    def fail(code, description):
        return redirect(add_query(redirect_uri, {"error": code, "error_description": description,
                                                 "state": args.get("state"), "iss": issuer()}))

    if args.get("response_type") != "code":
        return fail("unsupported_response_type", "Only response_type=code is supported.")
    scopes = parse_scopes(args.get("scope"))
    if "openid" not in scopes:
        return fail("invalid_scope", "The scope must include openid.")
    unknown = [s for s in scopes if s not in SCOPES]
    if unknown:
        return fail("invalid_scope", "Unknown scope: " + " ".join(unknown)[:100])
    challenge, method = args.get("code_challenge"), args.get("code_challenge_method", "plain")
    if challenge:
        if method != "S256":
            return fail("invalid_request", "code_challenge_method must be S256.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", challenge):
            return fail("invalid_request", "code_challenge must be a base64url SHA-256 (43 characters).")
    elif client["type"] == "public":
        return fail("invalid_request", "Apps without a client_secret must use PKCE (code_challenge).")
    for name, limit in (("state", 500), ("nonce", 255)):
        if len(args.get(name) or "") > limit:
            return fail("invalid_request", f"{name} is too long.")

    prompt = set((args.get("prompt") or "").split())
    user = session_user()
    if user is None:
        if "none" in prompt:
            return fail("login_required", "The person is not signed in to DoMailit.")
        return redirect("/login.html?" + urlencode({"next": request.full_path}))

    grant = oauth_grants.find_one({"user_id": user["_id"], "client_id": client["client_id"]})
    already_allowed = grant is not None and set(scopes) <= set(grant.get("scopes", []))
    if already_allowed and "consent" not in prompt:
        return issue_code(user, client, redirect_uri, scopes, args, redirect_given)
    if "none" in prompt:
        return fail("consent_required", "The person hasn't allowed this app yet.")

    request_id = secrets.token_urlsafe(24)
    oauth_requests.insert_one({
        "_id": request_id, "user_id": user["_id"], "client_id": client["client_id"],
        "redirect_uri": redirect_uri, "redirect_given": redirect_given, "scopes": scopes,
        "args": {k: args.get(k) for k in ("state", "nonce", "code_challenge") if args.get(k)},
        "restart": request.full_path, "expires": now_utc() + REQUEST_TTL,
    })
    return redirect("/oauth/consent?" + urlencode({"request": request_id}))


# ---------- step 2: the Allow screen ----------
def pending_request(request_id):
    if not isinstance(request_id, str) or len(request_id) > 64:
        return None
    req = oauth_requests.find_one({"_id": request_id, "user_id": g.user["_id"]})
    if req is None or req["expires"] <= now_utc():
        return None
    return req


@oauth_bp.get("/api/oauth/requests/<request_id>")
@login_required
def show_request(request_id):
    req = pending_request(request_id)
    client = find_client(req["client_id"]) if req else None
    if client is None:
        return jsonify({"error": "This sign-in request has expired. Go back to the app and try again."}), 404
    user = g.user
    return jsonify({
        "app": {"name": client["name"], "website": client["website"],
                "website_host": urlsplit(client["website"]).hostname,
                "redirect_host": urlsplit(req["redirect_uri"]).netloc,
                "official": bool(client.get("official"))},
        "scopes": [{"name": s, "text": SCOPES[s]} for s in req["scopes"]],
        "account": {"email": user["email"], "name": user.get("display_name") or user["username"]},
        "switch_url": "/login.html?" + urlencode({"add": "1", "next": req["restart"]}),
    })


@oauth_bp.post("/api/oauth/requests/<request_id>")
@login_required
def decide_request(request_id):
    req = pending_request(request_id)
    client = find_client(req["client_id"]) if req else None
    if client is None:
        return jsonify({"error": "This sign-in request has expired. Go back to the app and try again."}), 404
    oauth_requests.delete_one({"_id": req["_id"]})  # each Allow screen works once
    data = request.get_json(silent=True) or {}
    if data.get("allow") is not True:
        url = add_query(req["redirect_uri"], {"error": "access_denied",
                                              "error_description": "The person pressed Cancel.",
                                              "state": req["args"].get("state"), "iss": issuer()})
        return jsonify({"redirect": url})
    response = issue_code(g.user, client, req["redirect_uri"], req["scopes"], req["args"], req["redirect_given"])
    return jsonify({"redirect": response.location})


# ---------- step 3: the app's server swaps the code for tokens ----------
@oauth_bp.route("/oauth/token", methods=["POST", "OPTIONS"])
def token():
    if request.method == "OPTIONS":
        return ""
    if rate_limited(f"oauth-token:{request.remote_addr}", 120, 60):
        return oauth_error("slow_down", "Too many requests. Wait a minute.", 429)
    if rate_limited(f"oauth-secret:{request.remote_addr}", 20, 600, record=False):
        return oauth_error("invalid_client", "Too many wrong secrets. Wait 10 minutes.", 429)
    client, failed = client_from_request()
    if failed:
        return failed
    if request.form.get("grant_type") != "authorization_code":
        return oauth_error("unsupported_grant_type", "Only grant_type=authorization_code is supported.")
    code = request.form.get("code") or ""
    code_id = sha256(code)
    entry = oauth_codes.find_one_and_update({"_id": code_id, "used": False}, {"$set": {"used": True}})
    if entry is None:
        if oauth_codes.find_one({"_id": code_id}):
            # A code used twice may have been stolen: cancel what the first use got
            oauth_tokens.delete_many({"code_id": code_id})
        return oauth_error("invalid_grant", "The code is wrong, expired or already used.")
    if entry["expires"] <= now_utc() or entry["client_id"] != client["client_id"]:
        return oauth_error("invalid_grant", "The code is wrong, expired or already used.")
    sent_redirect = request.form.get("redirect_uri")
    if (entry["redirect_given"] or sent_redirect) and sent_redirect != entry["redirect_uri"]:
        return oauth_error("invalid_grant", "redirect_uri must be the same as in the authorize request.")
    if entry.get("code_challenge"):
        verifier = request.form.get("code_verifier") or ""
        if not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier) or not hmac.compare_digest(
                b64url(hashlib.sha256(verifier.encode()).digest()), entry["code_challenge"]):
            return oauth_error("invalid_grant", "code_verifier doesn't match the code_challenge.")
    user = users.find_one({"_id": entry["user_id"]})
    if not usable(user):
        return oauth_error("invalid_grant", "This DoMailit account is no longer active.")

    access_token = "dmat_" + secrets.token_urlsafe(32)
    now = int(time.time())
    oauth_tokens.insert_one({"_id": sha256(access_token), "client_id": client["client_id"],
                             "user_id": user["_id"], "scopes": entry["scopes"], "code_id": code_id,
                             "created_at": now_utc(), "expires": now_utc() + timedelta(seconds=TOKEN_SECONDS)})
    id_claims = {"iss": issuer(), "aud": client["client_id"], "iat": now, "exp": now + TOKEN_SECONDS,
                 "auth_time": entry.get("auth_time", now),
                 "at_hash": b64url(hashlib.sha256(access_token.encode()).digest()[:16]),
                 **claims_for(user, client["client_id"], entry["scopes"])}
    if entry.get("nonce"):
        id_claims["nonce"] = entry["nonce"]
    return no_store(jsonify({"access_token": access_token, "token_type": "Bearer",
                             "expires_in": TOKEN_SECONDS, "scope": " ".join(entry["scopes"]),
                             "id_token": sign_jwt(id_claims)}))


# ---------- step 4: read the person's details ----------
@oauth_bp.route("/oauth/userinfo", methods=["GET", "POST", "OPTIONS"])
def userinfo():
    if request.method == "OPTIONS":
        return ""
    auth = request.headers.get("Authorization", "")
    access_token = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
    entry = oauth_tokens.find_one({"_id": sha256(access_token)}) if access_token else None
    if entry is None or entry["expires"] <= now_utc():
        return oauth_error("invalid_token", "The access token is missing, wrong or expired.", 401,
                           {"WWW-Authenticate": 'Bearer error="invalid_token"'})
    user = users.find_one({"_id": entry["user_id"]})
    if not usable(user):
        return oauth_error("invalid_token", "This DoMailit account is no longer active.", 401,
                           {"WWW-Authenticate": 'Bearer error="invalid_token"'})
    return no_store(jsonify(claims_for(user, entry["client_id"], entry["scopes"])))


@oauth_bp.route("/oauth/revoke", methods=["POST", "OPTIONS"])
def revoke():
    if request.method == "OPTIONS":
        return ""
    client, failed = client_from_request()
    if failed:
        return failed
    oauth_tokens.delete_one({"_id": sha256(request.form.get("token") or ""), "client_id": client["client_id"]})
    return no_store(jsonify({}))  # RFC 7009: same answer whether or not the token existed


@oauth_bp.get("/oauth/picture/<user_id>/<version>/<sig>")
def picture(user_id, version, sig):
    oid = parse_object_id(user_id)
    user = users.find_one({"_id": oid}) if oid else None
    if user is None or not usable(user) or str(user.get("avatar_version", 0)) != version:
        return "", 404
    expected = hmac.new(_keys()["salt"], f"pic:{user_id}:{version}".encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(expected, sig) or not user.get("avatar_file_id"):
        return "", 404
    try:
        data = attachment_files.get(user["avatar_file_id"]).read()
    except Exception:
        return "", 404
    from routes.profile import image_type
    import io
    response = send_file(io.BytesIO(data), mimetype=image_type(data) or "application/octet-stream", max_age=86400)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cross-Origin-Resource-Policy"] = "cross-origin"
    return response


@oauth_bp.after_app_request
def oauth_cors(response):
    """Apps in the browser (React, Vue …) may call these directly. No cookies are used here."""
    if request.path in ("/oauth/token", "/oauth/userinfo", "/oauth/revoke", "/oauth/jwks",
                        "/.well-known/openid-configuration"):
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Max-Age"] = "86400"
    return response


# ---------- Developer portal: /developers ----------
def public_client(client, secret=None):
    data = {
        "client_id": client["client_id"], "name": client["name"], "website": client["website"],
        "type": client["type"], "redirect_uris": client["redirect_uris"],
        "secret_hint": client.get("secret_hint"), "created_at": to_iso(client.get("created_at")),
        "users": oauth_grants.count_documents({"client_id": client["client_id"]}),
    }
    if secret:
        data["client_secret"] = secret  # shown once, never again
    return data


def read_app_form(data, creating):
    """(fields, error)"""
    name = " ".join(str(data.get("name") or "").split())
    website = str(data.get("website") or "").strip()
    uris = data.get("redirect_uris")
    if isinstance(uris, str):
        uris = uris.split()
    uris = list(dict.fromkeys(str(u).strip() for u in (uris or []) if str(u).strip()))
    if not 2 <= len(name) <= 40:
        return None, "The app name must be 2 to 40 characters."
    if re.search(r"do\s*mail\s*it|mailspace", name, re.I) and g.user.get("role") != "admin":
        return None, "App names can't contain \"DoMailit\", so people aren't misled."
    if not valid_website(website):
        return None, "Enter the app's website as a full https:// address."
    if not 1 <= len(uris) <= MAX_REDIRECTS:
        return None, f"Add 1 to {MAX_REDIRECTS} redirect URIs."
    bad = [u for u in uris if not valid_redirect_uri(u)]
    if bad:
        return None, (f"\"{bad[0][:80]}\" isn't allowed. Use a full https:// address without # "
                      "(http:// works only for localhost while testing).")
    fields = {"name": name, "website": website, "redirect_uris": uris}
    if creating:
        kind = data.get("type", "confidential")
        if kind not in CLIENT_TYPES:
            return None, "Choose the app type."
        fields["type"] = kind
    return fields, None


def own_client(client_id):
    client = find_client(client_id)
    if client is None or client["owner_id"] != g.user["_id"]:
        return None
    return client


def new_secret():
    secret = "dmcs_" + secrets.token_urlsafe(32)
    return secret, {"secret_hash": sha256(secret), "secret_hint": secret[-4:]}


@oauth_bp.get("/api/developers/apps")
@login_required
def list_apps():
    found = oauth_clients.find({"owner_id": g.user["_id"], "status": "active"}).sort("created_at", DESCENDING)
    return jsonify({"apps": [public_client(c) for c in found], "max": MAX_APPS,
                    "can_create": g.user.get("account_type", "regular") == "regular"})


@oauth_bp.post("/api/developers/apps")
@login_required
def create_app():
    if g.user.get("account_type", "regular") != "regular":
        return jsonify({"error": "Temporary accounts can't register apps. Use a regular DoMailit account."}), 403
    if oauth_clients.count_documents({"owner_id": g.user["_id"], "status": "active"}) >= MAX_APPS:
        return jsonify({"error": f"You can have up to {MAX_APPS} apps. Delete one first."}), 400
    if rate_limited(f"oauth-create:{g.user['_id']}", 20, 86400):
        return jsonify({"error": "You made many apps today. Try again tomorrow."}), 429
    fields, problem = read_app_form(request.get_json(silent=True) or {}, creating=True)
    if problem:
        return jsonify({"error": problem}), 400
    secret = None
    client = {**fields, "client_id": "dm_" + secrets.token_hex(12), "owner_id": g.user["_id"],
              "status": "active", "created_at": now_utc(), "updated_at": now_utc()}
    if fields["type"] == "confidential":
        secret, stored = new_secret()
        client.update(stored)
    oauth_clients.insert_one(client)
    return jsonify({"app": public_client(client, secret)}), 201


@oauth_bp.patch("/api/developers/apps/<client_id>")
@login_required
def update_app(client_id):
    client = own_client(client_id)
    if client is None:
        return jsonify({"error": "App not found."}), 404
    fields, problem = read_app_form(request.get_json(silent=True) or {}, creating=False)
    if problem:
        return jsonify({"error": problem}), 400
    oauth_clients.update_one({"_id": client["_id"]}, {"$set": {**fields, "updated_at": now_utc()}})
    return jsonify({"app": public_client({**client, **fields})})


@oauth_bp.post("/api/developers/apps/<client_id>/secret")
@login_required
def rotate_secret(client_id):
    client = own_client(client_id)
    if client is None:
        return jsonify({"error": "App not found."}), 404
    if client["type"] != "confidential":
        return jsonify({"error": "This app type doesn't use a client secret."}), 400
    secret, stored = new_secret()
    oauth_clients.update_one({"_id": client["_id"]}, {"$set": {**stored, "updated_at": now_utc()}})
    return jsonify({"app": public_client({**client, **stored}, secret)})


@oauth_bp.delete("/api/developers/apps/<client_id>")
@login_required
def delete_app(client_id):
    client = own_client(client_id)
    if client is None:
        return jsonify({"error": "App not found."}), 404
    remove_client(client["client_id"])
    return jsonify({"ok": True})


def remove_client(client_id):
    oauth_clients.delete_one({"client_id": client_id})
    for coll in (oauth_grants, oauth_tokens, oauth_codes, oauth_requests):
        coll.delete_many({"client_id": client_id})


# ---------- Settings → Connected apps ----------
@oauth_bp.get("/api/oauth/grants")
@login_required
def list_grants():
    items = []
    for grant in oauth_grants.find({"user_id": g.user["_id"]}).sort("last_used_at", DESCENDING):
        client = find_client(grant["client_id"])
        if client is None:
            continue
        items.append({"client_id": client["client_id"], "name": client["name"], "website": client["website"],
                      "scopes": [{"name": s, "text": SCOPES.get(s, s)} for s in grant.get("scopes", [])],
                      "created_at": to_iso(grant.get("created_at")),
                      "last_used_at": to_iso(grant.get("last_used_at"))})
    return jsonify({"apps": items})


@oauth_bp.delete("/api/oauth/grants/<client_id>")
@login_required
def remove_grant(client_id):
    if not isinstance(client_id, str) or len(client_id) > 40:
        return jsonify({"error": "App not found."}), 404
    oauth_grants.delete_one({"user_id": g.user["_id"], "client_id": client_id})
    oauth_tokens.delete_many({"user_id": g.user["_id"], "client_id": client_id})
    return jsonify({"ok": True})


def delete_user_oauth(user_id):
    """Account deleted: their apps, and every app's access to them, go too."""
    for client in oauth_clients.find({"owner_id": user_id}, {"client_id": 1}):
        remove_client(client["client_id"])
    for coll in (oauth_grants, oauth_tokens, oauth_codes, oauth_requests):
        coll.delete_many({"user_id": user_id})
