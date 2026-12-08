"""domains.py — customers add their own domain, prove they own it,
and create email addresses on it (like info@yourbusiness.com)."""
import re
import secrets

import dns.exception
import dns.resolver
from flask import Blueprint, g, jsonify, request
from pymongo.errors import DuplicateKeyError

from config import Config
from database import addresses, domains
from email_service import (ResendError, create_resend_domain, delete_resend_domain,
                           get_resend_domain, verify_resend_domain)
from plans import is_premium
from security import contact_address, login_required, official_addresses, now_utc, parse_object_id, rate_limited, to_iso

domains_bp = Blueprint("domains", __name__, url_prefix="/api/domains")

DOMAIN_PATTERN = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
LOCAL_PART_PATTERN = re.compile(r"^[a-z0-9._]{1,30}$")
VERIFY_HOST = "_domailit"
OLD_VERIFY_HOST = "_mailspace"   # domains added before the rename
MAX_DOMAINS_PER_USER = 3
MAX_ADDRESSES_PER_DOMAIN = 10


def error(message, status=400):
    return jsonify({"error": message}), status


def clean_domain_name(value):
    """'https://www.Example.com/' -> 'www.example.com'"""
    name = str(value).strip().lower()
    name = re.sub(r"^https?://", "", name)
    return name.split("/")[0].rstrip(".")


# ---------- Outside email (Gmail, Outlook, …) for a customer's domain ----------
RECORD_PURPOSE = {
    "DKIM": "Signs your emails so Gmail and Outlook trust them",
    "SPF": "Allows DoMailit to send email for your domain",
    "Receiving MX": "Delivers email sent to your domain into DoMailit",
}


def outside_records(resend_domain):
    """Resend's DNS records, in the shape the website and app show."""
    out = []
    for r in (resend_domain or {}).get("records") or []:
        kind = r.get("record") or ""
        if kind == "Tracking":
            continue  # we don't use open/click tracking
        out.append({
            "record": kind,
            "type": r.get("type") or "",
            "host": r.get("name") or "@",
            "value": r.get("value") or "",
            "priority": r.get("priority"),
            "status": r.get("status") or "not_started",
            "purpose": RECORD_PURPOSE.get(kind, ""),
        })
    return out


def outside_state(records):
    """(can_send, can_receive) from the records' statuses."""
    send = [r for r in records if r["record"] in ("DKIM", "SPF")]
    receive = [r for r in records if r["record"] == "Receiving MX"]
    ok = lambda rs: bool(rs) and all(r["status"] == "verified" for r in rs)
    return ok(send), ok(receive)


def public_outside(d):
    records = d.get("outside_records") or []
    send, receive = bool(d.get("outside_send")), bool(d.get("outside_receive"))
    if d.get("status") != "verified":
        status = "locked"           # prove ownership first
    elif not d.get("resend_id"):
        status = d.get("outside_status") or "not_set_up"   # not_set_up | unavailable | failed
    elif send and receive:
        status = "active"
    elif send or receive:
        status = "partial"
    else:
        status = "pending"
    return {
        "status": status,
        "can_send": send,
        "can_receive": receive,
        "records": records,
        "message": d.get("outside_error") or "",
        "checked_at": to_iso(d.get("outside_checked_at")),
    }


def setup_outside(d):
    """Add the (ownership-verified) domain to Resend and save its DNS records.
    Never raises: problems are saved on the domain and shown to the user."""
    if d.get("resend_id"):
        return d
    update = {"outside_checked_at": now_utc()}
    try:
        created = create_resend_domain(d["name"])
        records = outside_records(created)
        update.update({"resend_id": created.get("id"), "outside_records": records,
                       "outside_send": False, "outside_receive": False,
                       "outside_status": "pending", "outside_error": ""})
    except ResendError as exc:
        text = str(exc)
        if "limit" in text.lower() or exc.status == 402:
            update.update({"outside_status": "unavailable",
                           "outside_error": "Outside email for new domains is coming soon: DoMailit has "
                                            "reached its current limit. Your domain works between "
                                            "DoMailit accounts in the meantime."})
        else:
            update.update({"outside_status": "failed",
                           "outside_error": f"We couldn't set up outside email yet: {text}"})
    domains.update_one({"_id": d["_id"]}, {"$set": update})
    return domains.find_one({"_id": d["_id"]})


def refresh_outside(d):
    """Ask Resend to re-check the DNS records and save what it says."""
    if not d.get("resend_id"):
        return d
    try:
        verify_resend_domain(d["resend_id"])
    except ResendError:
        pass  # still read the current state below
    try:
        info = get_resend_domain(d["resend_id"])
    except ResendError as exc:
        domains.update_one({"_id": d["_id"]}, {"$set": {"outside_error": str(exc), "outside_checked_at": now_utc()}})
        return domains.find_one({"_id": d["_id"]})
    records = outside_records(info)
    send, receive = outside_state(records)
    domains.update_one({"_id": d["_id"]}, {"$set": {
        "outside_records": records, "outside_send": send, "outside_receive": receive,
        "outside_error": "", "outside_checked_at": now_utc()}})
    return domains.find_one({"_id": d["_id"]})


def outside_send_problem(user, from_email):
    """None if `from_email` may email Gmail/Outlook/…; otherwise the reason (for the user)."""
    if from_email.endswith("@" + Config.MAIL_DOMAIN):
        return None
    domain = from_email.rsplit("@", 1)[-1]
    d = domains.find_one({"name": domain, "status": "verified"})
    if d and d.get("outside_send"):
        if not is_premium(user):
            return (f"Sending to outside addresses from {domain} is part of Premium. "
                    f"Renew Premium, or choose your @{Config.MAIL_DOMAIN} address in the From box.")
        return None
    return (f"{domain} isn't set up for outside email yet. Finish it in My domains → {domain}, "
            f"or choose your @{Config.MAIL_DOMAIN} address in the From box.")


def public_domain(d, domain_addresses=None):
    return {
        "id": str(d["_id"]),
        "name": d["name"],
        "status": d["status"],
        "created_at": to_iso(d["created_at"]),
        "verified_at": to_iso(d.get("verified_at")),
        "dns_records": [
            {
                "type": "TXT",
                "host": VERIFY_HOST,
                "value": f"domailit-verify={d['token']}",
                "purpose": "Proves you own this domain",
            },
        ],
        "addresses": domain_addresses or [],
        "outside": public_outside(d),
    }


def public_address(a):
    return {"id": str(a["_id"]), "email": a["email"]}


def find_domain(domain_id):
    """Find a domain that belongs to the logged-in user (or None)."""
    oid = parse_object_id(domain_id)
    if oid is None:
        return None
    return domains.find_one({"_id": oid, "owner_id": g.user["_id"]})


def allowed_from_addresses(user):
    """All addresses this user may send from: their main address + their custom ones."""
    emails = [user["email"]] + list(user.get("aliases", []))
    if user.get("role") == "admin":
        # Admins can write as the team: support@ first, then team@, hello@, …
        official = official_addresses()
        emails += [contact_address()] + sorted(official - {contact_address()})
    emails += [a["email"] for a in addresses.find({"user_id": user["_id"]}).sort("email", 1)]
    return emails


def lookup_txt(hostname):
    """Ask public DNS servers for the TXT records of a hostname."""
    resolver = dns.resolver.Resolver(configure=False)
    resolver.nameservers = ["1.1.1.1", "8.8.8.8"]  # Cloudflare and Google public DNS
    resolver.lifetime = 5
    try:
        answers = resolver.resolve(hostname, "TXT")
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer,
            dns.resolver.NoNameservers, dns.exception.Timeout):
        return []
    return [b"".join(r.strings).decode("utf-8", "replace") for r in answers]


# ---------- Domains ----------
@domains_bp.get("")
@login_required
def list_domains():
    uid = g.user["_id"]
    by_domain = {}
    for a in addresses.find({"user_id": uid}).sort("email", 1):
        by_domain.setdefault(a["domain_id"], []).append(public_address(a))

    cursor = domains.find({"owner_id": uid}).sort("created_at", 1)
    return jsonify({"domains": [public_domain(d, by_domain.get(d["_id"])) for d in cursor]})


@domains_bp.post("")
@login_required
def add_domain():
    name = clean_domain_name((request.get_json(silent=True) or {}).get("name", ""))

    if not DOMAIN_PATTERN.fullmatch(name):
        return error("Please enter a domain like yourbusiness.com")
    if name == Config.MAIL_DOMAIN:
        return error("That is DoMailit's own domain.")
    if not is_premium(g.user):
        return error("Custom domains are part of DoMailit Premium ($1/month). "
                     "Upgrade in Settings → Plan to add your own domain.", 403)
    if domains.count_documents({"owner_id": g.user["_id"]}) >= MAX_DOMAINS_PER_USER:
        return error(f"You can add up to {MAX_DOMAINS_PER_USER} domains.")
    if domains.find_one({"name": name, "status": "verified"}):
        return error("This domain is already verified by another DoMailit account.", 409)

    doc = {
        "owner_id": g.user["_id"],
        "name": name,
        "token": secrets.token_hex(16),  # the secret code the owner must publish
        "status": "pending",
        "created_at": now_utc(),
    }
    try:
        doc["_id"] = domains.insert_one(doc).inserted_id
    except DuplicateKeyError:
        return error("You have already added this domain.", 409)

    return jsonify({"domain": public_domain(doc)}), 201


@domains_bp.post("/<domain_id>/verify")
@login_required
def verify_domain(domain_id):
    if rate_limited(f"verify:{g.user['_id']}", 20, 600):
        return error("Too many checks. Please wait a few minutes.", 429)

    d = find_domain(domain_id)
    if d is None:
        return error("Domain not found.", 404)
    if d["status"] == "verified":
        return jsonify({"domain": public_domain(d, domain_addresses(d)), "message": "This domain is already verified."})

    expected = f"domailit-verify={d['token']}"
    found = lookup_txt(f"{VERIFY_HOST}.{d['name']}")
    # Records made before the rename (_mailspace / mailspace-verify=) still count
    old_ok = f"mailspace-verify={d['token']}" in lookup_txt(f"{OLD_VERIFY_HOST}.{d['name']}") if expected not in found else False
    if old_ok:
        found = [expected]

    if expected not in found:
        if found:
            return error(
                f"We found a TXT record at {VERIFY_HOST}.{d['name']}, but its value is different. "
                f"Expected: {expected}"
            )
        return error(
            f"We couldn't find the TXT record at {VERIFY_HOST}.{d['name']} yet. "
            "DNS changes usually take a few minutes, sometimes longer. Please try again soon."
        )

    try:
        domains.update_one(
            {"_id": d["_id"]},
            {"$set": {"status": "verified", "verified_at": now_utc()}},
        )
    except DuplicateKeyError:
        return error("Another DoMailit account has already verified this domain.", 409)

    d = setup_outside(domains.find_one({"_id": d["_id"]}))  # next step: records for Gmail/Outlook
    return jsonify({"domain": public_domain(d, domain_addresses(d)), "message": f"{d['name']} is verified! 🎉"})


def domain_addresses(d):
    return [public_address(a) for a in addresses.find({"domain_id": d["_id"]}).sort("email", 1)]


@domains_bp.post("/<domain_id>/outside")
@login_required
def outside_setup_or_check(domain_id):
    """Set up outside email for a verified domain, or re-check its DNS records."""
    if rate_limited(f"outside:{g.user['_id']}", 20, 600):
        return error("Too many checks. Please wait a few minutes.", 429)
    d = find_domain(domain_id)
    if d is None:
        return error("Domain not found.", 404)
    if d["status"] != "verified":
        return error("Verify that you own the domain first.")
    if not is_premium(g.user):
        return error("Outside email for your domain is part of DoMailit Premium.", 403)
    if d.get("resend_id"):
        d = refresh_outside(d)
    else:
        d = setup_outside(d)
    out = public_outside(d)
    msg = {"active": f"All set! {d['name']} can now send and receive email from anywhere. 🎉",
           "partial": "Almost there: some records are verified, others are still waiting.",
           "pending": "We couldn't see all the records yet. DNS changes can take from a few minutes up to a few hours.",
           }.get(out["status"], out["message"])
    return jsonify({"domain": public_domain(d, domain_addresses(d)), "message": msg})


@domains_bp.delete("/<domain_id>")
@login_required
def remove_domain(domain_id):
    d = find_domain(domain_id)
    if d is None:
        return error("Domain not found.", 404)
    if d.get("resend_id"):
        try:
            delete_resend_domain(d["resend_id"])  # frees the slot in our Resend account
        except ResendError:
            pass
    addresses.delete_many({"domain_id": d["_id"]})  # its addresses go too
    domains.delete_one({"_id": d["_id"]})
    return jsonify({"ok": True})


# ---------- Addresses on a verified domain ----------
@domains_bp.post("/<domain_id>/addresses")
@login_required
def create_address(domain_id):
    d = find_domain(domain_id)
    if d is None:
        return error("Domain not found.", 404)
    if d["status"] != "verified":
        return error("Verify the domain before creating addresses.")

    local = str((request.get_json(silent=True) or {}).get("local_part", "")).strip().lower()
    if not LOCAL_PART_PATTERN.fullmatch(local) or ".." in local \
            or local.startswith(".") or local.endswith("."):
        return error("Use 1–30 characters: lowercase letters, numbers, dot or underscore.")
    if addresses.count_documents({"domain_id": d["_id"]}) >= MAX_ADDRESSES_PER_DOMAIN:
        return error(f"You can create up to {MAX_ADDRESSES_PER_DOMAIN} addresses per domain.")

    doc = {
        "user_id": g.user["_id"],
        "domain_id": d["_id"],
        "email": f"{local}@{d['name']}",
        "created_at": now_utc(),
    }
    try:
        doc["_id"] = addresses.insert_one(doc).inserted_id
    except DuplicateKeyError:
        return error("That address already exists.", 409)

    return jsonify({"address": public_address(doc)}), 201


@domains_bp.delete("/<domain_id>/addresses/<address_id>")
@login_required
def delete_address(domain_id, address_id):
    d = find_domain(domain_id)
    oid = parse_object_id(address_id)
    if d is None or oid is None:
        return error("Address not found.", 404)
    result = addresses.delete_one({"_id": oid, "domain_id": d["_id"], "user_id": g.user["_id"]})
    if result.deleted_count == 0:
        return error("Address not found.", 404)
    return jsonify({"ok": True})


@domains_bp.get("/from-addresses")
@login_required
def from_addresses():
    """Addresses for the "From" dropdown in Compose."""
    return jsonify({"addresses": allowed_from_addresses(g.user)})