"""welcome_mail.py — the "Welcome to DoMailit" email.

Only NEW accounts get it, right after sign-up (older accounts are never emailed).
What it says depends on the kind of account they created:
    temporary account   → "will be closed on ..."
    free Premium month  → "Premium is on us until ..."
    paid Premium        → "Your Premium is active until ..."
    Free plan           → what Free includes + "See Premium"
Admins don't get it. Sent from support@ (blue verified tick) into their inbox. It also works as proof that the person really has a
DoMailit account (signup date + address), e.g. for Trustpilot.

The Trustpilot part is a plain link to our public page (no invitation, no
reward, no "5 stars") — people can leave an honest review once they've tried it.
"""
from mail_design import (SITE, TRUSTPILOT_URL, address_card, box, bullets, button, divider, esc,
                         link, page, para, steps, title, FONT, INK, TEXT)
from datetime import timedelta

from plans import LIMITS
from security import contact_address, now_utc


def date_text(when):
    return f"{when.day} {when.strftime('%B %Y')}" if when else ""


def account_state(user, now=None):
    """(trial_until, paid_until, expires) as text — at most one is filled in."""
    now = now or now_utc()
    if user.get("expires_at"):
        return "", "", date_text(user["expires_at"])
    until = user.get("premium_until")
    if until and until > now:
        return (date_text(until), "", "") if user.get("premium_trial") else ("", date_text(until), "")
    return "", "", ""


def build(user, now=None):
    """Returns (subject, plain_text, html) for this user, as their account is right now."""
    now = now or now_utc()
    name = user.get("display_name") or user["username"]
    email = user["email"]
    created = date_text(user.get("created_at"))
    is_new = not user.get("created_at") or now - user["created_at"] < timedelta(days=2)
    trial_until, paid_until, expires = account_state(user, now)
    inbox = SITE + "/inbox"
    app = SITE + "/download/android"
    security = SITE + "/settings.html#security"
    plan = SITE + "/settings.html#plan"
    support = contact_address()

    subject = ("Welcome to DoMailit — your new address is ready" if is_new
               else "Welcome to DoMailit — your account at a glance")

    # ---------- plain text (what search, previews and old apps use) ----------
    text = [f"Hi {name},", "",
            "Welcome to DoMailit! Your new email address is ready:" if is_new
            else "Welcome to DoMailit! Here's your account at a glance:", "",
            f"    {email}", f"    Created on {created}", ""]
    if trial_until:
        text += [f"Premium is on us until {trial_until}: your own domain, 10 GB storage, "
                 "25 MB attachments and the verified badge. Nothing is charged — after that "
                 "your account simply goes back to the Free plan.", ""]
    if paid_until:
        text += [f"Your DoMailit Premium is active until {paid_until}: your own domain, 10 GB storage, "
                 "25 MB attachments and the verified badge. Thank you for your support!", ""]
    if not trial_until and not paid_until and not expires:
        free = LIMITS["free"]
        text += [f"Your Free plan includes {free['storage_gb']} GB storage, {free['file_mb']} MB attachments "
                 f"and up to {free['accounts']} accounts signed in at once. Need your own domain or more "
                 f"space? See Premium: {plan}", ""]
    if expires:
        text += [f"This is a temporary account. It will be closed on {expires}.", ""]
    text += ["Get started:",
             "  1. Send your first email — tap Compose on the website or in the app.",
             f"  2. Get the Android app: {app}",
             f"  3. Turn on two-step verification in Settings → Security: {security}", "",
             f"Open your inbox: {inbox}", "",
             "Once you've had a chance to try DoMailit, we'd love to hear about your experience "
             f"on Trustpilot: {TRUSTPILOT_URL}", "",
             f"Questions? Just reply to this email or write to {support}.", "",
             "The DoMailit team"]
    plain = "\n".join(text)

    # ---------- designed version ----------
    blocks = [
        title(f"Welcome to DoMailit, {name}!"),
        para("Your new inbox is ready. Simple, private email — on the web and on your phone." if is_new
             else "Thanks for being part of DoMailit. Here's everything about your account in one place."),
        address_card(email, f"Created on {created}" if created else "",
                     heading="Your new address" if is_new else "Your address"),
    ]
    if trial_until:
        blocks.append(box(
            f'<div style="font-family:{FONT};font-size:15px;font-weight:700;color:{INK}">'
            f'&#127873; Premium is on us until {esc(trial_until)}</div>'
            f'<div style="margin-top:8px">{bullets(["Your own domain (you@yourcompany.com)", "10 GB storage and 25 MB attachments", "The blue verified badge next to your name"], links=False)}</div>'
            f'<div style="font-family:{FONT};font-size:13px;line-height:1.6;color:{TEXT};margin-top:-6px">'
            f'Nothing is charged. When the month ends, your account simply goes back to the Free plan '
            f'and all your emails stay where they are.</div>',
            color="#EEF6FF", border="#C7DBFB"))
    if paid_until:
        blocks.append(box(
            f'<div style="font-family:{FONT};font-size:15px;font-weight:700;color:{INK}">'
            f'&#11088; Your Premium is active until {esc(paid_until)}</div>'
            f'<div style="margin-top:8px">{bullets(["Your own domain (you@yourcompany.com)", "10 GB storage and 25 MB attachments", "The blue verified badge next to your name"], links=False)}</div>'
            f'<div style="font-family:{FONT};font-size:13px;line-height:1.6;color:{TEXT};margin-top:-6px">'
            f'Thank you for supporting DoMailit! Nothing renews by itself — add time any time in '
            f'{link("Settings → Plan", plan)}.</div>',
            color="#EEF6FF", border="#C7DBFB"))
    if not trial_until and not paid_until and not expires:  # a plain Free account
        free = LIMITS["free"]
        included = bullets(["%s GB storage and %s MB attachments" % (free["storage_gb"], free["file_mb"]),
                            "Up to %s accounts signed in at once" % free["accounts"],
                            "Web inbox and the Android app"], links=False)
        blocks.append(box(
            f'<div style="font-family:{FONT};font-size:15px;font-weight:700;color:{INK}">'
            f'Your Free plan includes</div>'
            f'<div style="margin-top:8px">{included}</div>'
            f'<div style="font-family:{FONT};font-size:13px;line-height:1.6;color:{TEXT};margin-top:-6px">'
            f'Need your own domain or more space? {link("See Premium", plan)}</div>',
            color="#F1F5FB", border="#DCE5F3"))
    if expires:
        blocks.append(box(
            f'<div style="font-family:{FONT};font-size:14px;line-height:1.6;color:{TEXT}">'
            f'This is a <b>temporary account</b>. It will be closed on <b>{esc(expires)}</b>.</div>',
            color="#FFF8EB", border="#F5DFB3"))
    blocks += [
        f'<div style="font-family:{FONT};font-size:17px;font-weight:700;color:{INK};margin:6px 0 14px 0">'
        f'Get started in 3 steps</div>',
        steps([
            ("Send your first email", "Tap <b>Compose</b> on the website or in the app."),
            ("Get the Android app", f"Your inbox in your pocket, with instant notifications. {link('Download', app)}"),
            ("Protect your account", f"Turn on two-step verification in {link('Settings → Security', security)}."),
        ]),
        button("Open your inbox", inbox),
        divider(),
        f'<div style="font-family:{FONT};font-size:17px;font-weight:700;color:{INK};margin:0 0 8px 0">'
        f'&#11088; Tell us what you think</div>',
        para("Once you've had a chance to try DoMailit, we'd love to hear about your experience on "
             "Trustpilot. Every honest review helps us get better."),
        button("Review us on Trustpilot", TRUSTPILOT_URL, outline=True),
        para(f"Questions? Just reply to this email or write to {support} — a real person will answer."),
        para("The DoMailit team", muted=True),
    ]
    html = page(blocks, label="Welcome", to_email=email,
                preheader=f"Your new address {email} is ready. Here's how to get started.")
    return subject, plain, html


def send(user):
    """Deliver the welcome email into this user's inbox. Never raises."""
    try:
        from system_mail import deliver
        subject, plain, html = build(user)
        deliver([user], contact_address(), "DoMailit", subject, plain, via="welcome", html=html)
    except Exception:
        pass  # a failed welcome email never stops the sign-up
