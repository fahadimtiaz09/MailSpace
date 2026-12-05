"""mail_design.py — DoMailit's own email design (header + footer) for system emails.

Every email DoMailit itself sends (welcome, Premium, trial, security, alerts)
gets the same look:
    ┌───────────────────────────────┐
    │  [logo] DoMailit      LABEL   │  ← navy/blue header
    │                               │
    │  Title                        │
    │  text, lists, button…         │  ← content
    │                               │
    │  links · "never asks for your │  ← footer
    │  password" · © DoMailit       │
    └───────────────────────────────┘

    html = page(blocks, label="Welcome", preheader="...", to_email=user["email"])
    html = from_text(body, label="Premium", to_email=...)   # turn a plain-text email into the design

Only inline styles and tables are used (that's what every email app understands).
Inside DoMailit the logo is sent inside the email (data: image, shows straight away);
for emails to Gmail/Outlook it's loaded from domailit.com (external=True).
"""
import base64
import html as _html
import os
import re
from datetime import datetime

from config import Config

SITE = (Config.SITE_URL or "https://domailit.com").rstrip("/")
TRUSTPILOT_URL = "https://www.trustpilot.com/review/domailit.com?utm_source=welcome-email"

NAVY = "#0B1F3A"
BLUE = "#2563EB"
INK = "#0F172A"
TEXT = "#334155"
MUTED = "#64748B"
LINE = "#E2E8F0"
PAGE = "#EEF2F7"
FONT = "'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


def _logo_data():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend", "mail-logo.png")
    try:
        with open(path, "rb") as f:
            return "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")
    except OSError:
        return None


LOGO_INLINE = _logo_data()
LOGO_URL = SITE + "/mail-logo.png"


def esc(text):
    return _html.escape(str(text), quote=True)


# ---------- building blocks (each returns an HTML string) ----------

def title(text):
    return (f'<h1 style="margin:0 0 14px 0;font-family:{FONT};font-size:24px;line-height:1.3;'
            f'font-weight:700;color:{INK}">{esc(text)}</h1>')


def para(text, html=False, muted=False):
    body = text if html else linkify(esc(text))
    color = MUTED if muted else TEXT
    return (f'<p style="margin:0 0 16px 0;font-family:{FONT};font-size:15px;line-height:1.65;'
            f'color:{color}">{body}</p>')


def button(label, url, outline=False):
    if outline:
        cell = f'border:1.5px solid {BLUE};border-radius:10px'
        link = f'color:{BLUE};background-color:#ffffff'
        bg = ""
    else:
        cell = "border-radius:10px"
        link = f"color:#ffffff;background-color:{BLUE}"
        bg = f' bgcolor="{BLUE}"'
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:6px 0 22px 0">'
            f'<tr><td{bg} style="{cell}">'
            f'<a href="{esc(url)}" style="display:inline-block;padding:13px 26px;font-family:{FONT};'
            f'font-size:15px;font-weight:600;text-decoration:none;border-radius:10px;{link}">{esc(label)}</a>'
            f'</td></tr></table>')


def bullets(items, links=True):
    fmt = (lambda t: linkify(esc(t))) if links else esc
    rows = "".join(
        f'<tr><td valign="top" style="width:22px;padding:0 0 8px 0;font-family:{FONT};font-size:15px;'
        f'line-height:1.6;color:{BLUE};font-weight:700">&#10003;</td>'
        f'<td style="padding:0 0 8px 0;font-family:{FONT};font-size:15px;line-height:1.6;color:{TEXT}">'
        f'{fmt(item)}</td></tr>'
        for item in items)
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
            f'style="margin:0 0 16px 0">{rows}</table>')


def details(pairs):
    """Small key/value box, e.g. Email / To / Reason."""
    rows = "".join(
        f'<tr><td valign="top" style="padding:4px 14px 4px 0;font-family:{FONT};font-size:13px;color:{MUTED};'
        f'white-space:nowrap">{esc(k)}</td><td style="padding:4px 0;font-family:{FONT};font-size:14px;'
        f'color:{INK};word-break:break-word">{linkify(esc(v))}</td></tr>'
        for k, v in pairs)
    return box(f'<table role="presentation" cellpadding="0" cellspacing="0" border="0">{rows}</table>')


def box(inner, color="#F1F5FB", border="#DCE5F3"):
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
            f'style="margin:0 0 20px 0"><tr><td bgcolor="{color}" style="background-color:{color};'
            f'border:1px solid {border};border-radius:12px;padding:16px 18px">{inner}</td></tr></table>')


def address_card(email, note="", heading="Your new address"):
    small = (f'<div style="margin-top:4px;font-family:{FONT};font-size:13px;color:{MUTED}">{esc(note)}</div>'
             if note else "")
    return box(f'<div style="font-family:{FONT};font-size:12px;letter-spacing:.06em;text-transform:uppercase;'
               f'color:{MUTED};font-weight:600">{esc(heading)}</div>'
               f'<div style="margin-top:6px;font-family:Consolas,Menlo,monospace;font-size:19px;font-weight:700;'
               f'color:{BLUE};word-break:break-all">{esc(email)}</div>{small}')


def steps(items):
    """Numbered steps: [(heading, text), ...]"""
    rows = ""
    for n, (head, text) in enumerate(items, 1):
        rows += (
            f'<tr><td valign="top" style="width:40px;padding:0 0 16px 0">'
            f'<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td width="28" height="28" align="center" bgcolor="#E8EFFD" style="width:28px;height:28px;'
            f'background-color:#E8EFFD;border-radius:14px;font-family:{FONT};font-size:13px;font-weight:700;'
            f'color:{BLUE};text-align:center;line-height:28px">{n}</td></tr></table></td>'
            f'<td valign="top" style="padding:3px 0 16px 0;font-family:{FONT}">'
            f'<div style="font-size:15px;font-weight:600;color:{INK}">{esc(head)}</div>'
            f'<div style="margin-top:2px;font-size:14px;line-height:1.6;color:{TEXT}">{text}</div></td></tr>'
        )
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
            f'style="margin:4px 0 8px 0">{rows}</table>')


def divider():
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
            f'style="margin:8px 0 22px 0"><tr><td style="border-top:1px solid {LINE};font-size:0;'
            f'line-height:0">&nbsp;</td></tr></table>')


def link(label, url):
    return f'<a href="{esc(url)}" style="color:{BLUE};text-decoration:none;font-weight:600">{esc(label)}</a>'


URL_RE = re.compile(r"(https?://[^\s<>&\"']+[^\s<>&\"'.,;:!?)])")
MAIL_RE = re.compile(r"(?<![\w.+-])([\w.+-]+@[\w-]+(?:\.[\w-]+)+)")


def linkify(escaped):
    """Make links and email addresses in already-escaped text clickable."""
    escaped = URL_RE.sub(lambda m: f'<a href="{m.group(1)}" style="color:{BLUE};text-decoration:none">'
                                   f'{m.group(1)}</a>', escaped)
    parts = re.split(r"(<a [^>]*>.*?</a>)", escaped)
    for i in range(0, len(parts), 2):
        parts[i] = MAIL_RE.sub(lambda m: f'<a href="mailto:{m.group(1)}" style="color:{BLUE};'
                                         f'text-decoration:none">{m.group(1)}</a>', parts[i])
    return "".join(parts)


# ---------- the whole page ----------

def page(blocks, label="", preheader="", to_email="", external=False):
    """Wrap content blocks (HTML strings) in DoMailit's header and footer."""
    logo = LOGO_URL if external else LOGO_INLINE
    logo_cell = (f'<td valign="middle" style="padding-right:12px"><table role="presentation" cellpadding="0" '
                 f'cellspacing="0" border="0"><tr><td bgcolor="#ffffff" style="background-color:#ffffff;'
                 f'border-radius:11px;padding:6px"><img src="{logo}" width="28" height="29" alt="DoMailit" '
                 f'style="display:block;border:0;width:28px;height:29px"></td></tr></table></td>') if logo else ""
    tag = (f'<td align="right" valign="middle"><span style="display:inline-block;padding:5px 11px;'
           f'border:1px solid rgba(255,255,255,.35);border-radius:999px;font-family:{FONT};font-size:11px;'
           f'font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:#DBEAFE">{esc(label)}</span>'
           f'</td>') if label else ""
    hidden = (f'<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:{PAGE};font-size:1px;'
              f'line-height:1px">{esc(preheader)}</div>') if preheader else ""
    year = datetime.utcnow().year
    sep = f'<span style="color:#CBD5E1">&nbsp;&nbsp;·&nbsp;&nbsp;</span>'
    links = sep.join(
        f'<a href="{url}" style="color:{MUTED};text-decoration:none;font-weight:600">{name}</a>'
        for name, url in (("Website", SITE + "/"), ("Help", SITE + "/#faq"),
                          ("Privacy", SITE + "/privacy.html"), ("Get the app", SITE + "/download/android")))
    why = (f"You're receiving this because you have a DoMailit account ({esc(to_email)})."
           if to_email else "You're receiving this because you have a DoMailit account.")

    return (
        f'{hidden}'
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" bgcolor="{PAGE}" '
        f'style="background-color:{PAGE};width:100%"><tr><td align="center" style="padding:28px 12px">'

        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
        f'style="max-width:600px;width:100%;background-color:#ffffff;border:1px solid {LINE};'
        f'border-radius:18px;border-collapse:separate;overflow:hidden">'

        # header
        f'<tr><td bgcolor="{NAVY}" style="background-color:{NAVY};'
        f'background-image:linear-gradient(135deg,{BLUE} 0%,#1E3A8A 55%,{NAVY} 100%);'
        f'border-radius:18px 18px 0 0;padding:22px 28px">'
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%"><tr>'
        f'<td valign="middle"><table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
        f'{logo_cell}<td valign="middle" style="font-family:{FONT};font-size:22px;font-weight:700;'
        f'letter-spacing:-.01em;color:#ffffff">Do<span style="color:#93C5FD">Mailit</span></td>'
        f'</tr></table></td>{tag}</tr></table></td></tr>'

        # content
        f'<tr><td style="padding:32px 32px 14px 32px">{"".join(blocks)}</td></tr>'

        # footer
        f'<tr><td bgcolor="#F8FAFC" style="background-color:#F8FAFC;border-top:1px solid {LINE};'
        f'border-radius:0 0 18px 18px;padding:22px 28px;text-align:center">'
        f'<div style="font-family:{FONT};font-size:14px;font-weight:700;color:{INK}">'
        f'Do<span style="color:{BLUE}">Mailit</span></div>'
        f'<div style="margin:2px 0 12px 0;font-family:{FONT};font-size:12px;color:{MUTED}">'
        f'Simple, private email for everyone</div>'
        f'<div style="margin:0 0 12px 0;font-family:{FONT};font-size:12px">{links}</div>'
        f'<div style="font-family:{FONT};font-size:11px;line-height:1.6;color:#94A3B8">'
        f'DoMailit will never ask for your password or codes by email.<br>{why}<br>'
        f'&copy; {year} DoMailit</div>'
        f'</td></tr>'

        f'</table></td></tr></table>'
    )


# ---------- plain text → design (for the existing system emails) ----------

GREETING = re.compile(r"^(hi|hello|dear)\b", re.I)
LINK_LINE = re.compile(r"^(.{2,40}?):\s*(https?://\S+)$")
KV_LINE = re.compile(r"^([A-Z][\w /-]{1,24}):\s{1,}(.+)$")


def from_text(body, label="", to_email="", external=False, heading=""):
    """Turn a plain-text system email into the designed version.
    • "  • item" lines → check list
    • "Label: https://..." → a button
    • a block of "Key:   value" lines → a details box
    • everything else → paragraphs (links clickable)"""
    blocks = [title(heading)] if heading else []
    for chunk in re.split(r"\n\s*\n", (body or "").strip()):
        lines = [l.rstrip() for l in chunk.split("\n") if l.strip()]
        if not lines:
            continue
        if all(l.lstrip().startswith(("•", "-", "*")) for l in lines):
            blocks.append(bullets([l.lstrip()[1:].strip() for l in lines]))
            continue
        if len(lines) == 1 and LINK_LINE.match(lines[0].strip()):
            name, url = LINK_LINE.match(lines[0].strip()).groups()
            blocks.append(button(name, url))
            continue
        if all(KV_LINE.match(l.strip()) for l in lines) and len(lines) >= 2:
            blocks.append(details([KV_LINE.match(l.strip()).groups() for l in lines]))
            continue
        if len(lines) == 1 and KV_LINE.match(lines[0].strip()) and len(lines[0]) < 90:
            k, v = KV_LINE.match(lines[0].strip()).groups()
            blocks.append(details([(k, v)]))
            continue
        # lines that were only wrapped to fit (next one starts in lowercase) join back up
        merged = [lines[0].strip()]
        for l in lines[1:]:
            l = l.strip()
            if l[:1].islower():
                merged[-1] += " " + l
            else:
                merged.append(l)
        text = "<br>".join(linkify(esc(l)) for l in merged)
        signoff = lines[-1].strip().lower().startswith("the domailit")
        blocks.append(para(text, html=True, muted=signoff))
    preheader = next((l for l in (body or "").split("\n") if l.strip() and not GREETING.match(l.strip())), "")
    return page(blocks, label=label, preheader=preheader[:140], to_email=to_email, external=external)
