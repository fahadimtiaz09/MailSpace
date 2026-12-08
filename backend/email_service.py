"""email_service.py — sends email to outside addresses (Gmail, Outlook, ...) through Resend."""
import base64
import json
import urllib.error
import urllib.request

from config import Config

RESEND_URL = "https://api.resend.com/emails"
RECEIVING_URL = "https://api.resend.com/emails/receiving/"
ATTACH_LIST_URL = "https://api.resend.com/emails/receiving/{}/attachments"


def fetch_received_email(email_id):
    """Get the full content (text, subject, from, to) of a received email, or None."""
    if not Config.RESEND_API_KEY:
        return None
    req = urllib.request.Request(
        RECEIVING_URL + email_id,
        method="GET",
        headers={"Authorization": f"Bearer {Config.RESEND_API_KEY}", "User-Agent": "DoMailit/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
        return None


def fetch_received_attachments(email_id):
    """List a received email's attachments (each has a temporary download_url)."""
    if not Config.RESEND_API_KEY:
        return []
    req = urllib.request.Request(
        ATTACH_LIST_URL.format(email_id),
        method="GET",
        headers={"Authorization": f"Bearer {Config.RESEND_API_KEY}", "User-Agent": "DoMailit/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
        return []
    if isinstance(data, list):
        return data
    return data.get("data") or data.get("attachments") or []


def download_bytes(url, max_bytes):
    """Download a file from a URL, up to max_bytes + 1. Returns bytes or None."""
    req = urllib.request.Request(url, headers={"User-Agent": "DoMailit/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.read(max_bytes + 1)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
        return None

class ExternalSendError(Exception):
    """The email provider did not accept the email."""


def external_sending_ready():
    return bool(Config.RESEND_API_KEY)


def send_external(from_email, from_name, to_emails, subject, body, attachments=None, html=None):
    """Hand the email to Resend and return Resend's id for it.
    attachments = list of (filename, bytes). Raises ExternalSendError if it fails."""
    payload = {
        "from": f"{from_name} <{from_email}>",
        "to": to_emails,
        "subject": subject or "(no subject)",
        "text": body or " ",
    }
    if html:
        payload["html"] = html  # designed version (DoMailit's own emails); "text" stays for plain-text apps
    if attachments:
        payload["attachments"] = [
            {"filename": name, "content": base64.b64encode(data).decode("ascii")}
            for name, data in attachments
        ]

    request = urllib.request.Request(
        RESEND_URL,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {Config.RESEND_API_KEY}",  # the secret key from .env
            "Content-Type": "application/json",
            "User-Agent": "DoMailit/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("message", "")
        except Exception:
            detail = ""
        raise ExternalSendError(detail or f"The email provider returned error {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError):
        raise ExternalSendError("Could not reach the email provider. Please try again.") from None

    return result.get("id")


# ---------- Customers' own domains (Resend Domains API) ----------
# To send from info@yourbusiness.com to Gmail/Outlook, and to receive mail there,
# the domain has to be added to our Resend account and verified with DNS records
# (DKIM + SPF for sending, an MX record for receiving).
DOMAINS_URL = "https://api.resend.com/domains"


class ResendError(Exception):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


def resend_api(method, url, body=None):
    if not Config.RESEND_API_KEY:
        raise ResendError("Outside email isn't set up on this server.")
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        method=method,
        headers={
            "Authorization": f"Bearer {Config.RESEND_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "DoMailit/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("message", "")
        except Exception:
            detail = ""
        raise ResendError(detail or f"The email provider returned error {exc.code}.", exc.code) from None
    except (urllib.error.URLError, TimeoutError):
        raise ResendError("Could not reach the email provider. Please try again.") from None


def create_resend_domain(name):
    """Add a customer's domain (sending + receiving). Returns Resend's domain object."""
    return resend_api("POST", DOMAINS_URL, {
        "name": name,
        "capabilities": {"sending": "enabled", "receiving": "enabled"},
    })


def get_resend_domain(resend_id):
    return resend_api("GET", f"{DOMAINS_URL}/{resend_id}")


def verify_resend_domain(resend_id):
    """Ask Resend to look up the DNS records again (it re-checks in the background)."""
    return resend_api("POST", f"{DOMAINS_URL}/{resend_id}/verify")


def delete_resend_domain(resend_id):
    return resend_api("DELETE", f"{DOMAINS_URL}/{resend_id}")
