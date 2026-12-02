"""config.py — all settings in one place. Secrets come from the .env file."""
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent  # the main project folder
load_dotenv(BASE_DIR / ".env")
# On the server the settings live in /etc/domailit.env (systemd loads it for the app;
# this lets scripts like encrypt_mail.py read it too). Existing values are not overwritten.
if os.path.exists("/etc/domailit.env") and os.access("/etc/domailit.env", os.R_OK):
    load_dotenv("/etc/domailit.env")


class Config:
    APP_ENV = os.getenv("APP_ENV", "development")
    IS_PRODUCTION = APP_ENV == "production"
    DEBUG = not IS_PRODUCTION

    SECRET_KEY = os.getenv("SECRET_KEY")
    MONGODB_URI = os.getenv("MONGODB_URI")
    MONGODB_DATABASE = os.getenv("MONGODB_DATABASE", "mailspace")
    MAIL_DOMAIN = os.getenv("MAIL_DOMAIN", "mailspace.local").lower()
    RESEND_API_KEY = os.getenv("RESEND_API_KEY")            # for emails to Gmail, Outlook, ...
    INBOUND_SECRET = os.getenv("INBOUND_SECRET")            # protects the inbound webhook URL
    # Android APKs for "Download for Android" (kept on the server, not on GitHub)
    DOWNLOADS_DIR = os.getenv("DOWNLOADS_DIR", "/opt/domailit-downloads")
    # Visitor statistics on the public pages (home, sign-in, sign-up, legal). Never inside the inbox.
    GA_MEASUREMENT_ID = os.getenv("GA_MEASUREMENT_ID", "").strip()     # Google Analytics, e.g. G-ABC123XYZ
    CLARITY_PROJECT_ID = os.getenv("CLARITY_PROJECT_ID", "").strip()   # Microsoft Clarity heatmaps
    # Premium payments (Binance Pay merchant account → API management)
    BINANCE_PAY_API_KEY = os.getenv("BINANCE_PAY_API_KEY", "").strip()
    BINANCE_PAY_SECRET = os.getenv("BINANCE_PAY_SECRET", "").strip()
    # Manual payments (until there is a merchant account): our Binance ID people send USDT to with Binance Pay
    BINANCE_PAY_ID = os.getenv("BINANCE_PAY_ID", "").strip()
    SITE_URL = os.getenv("SITE_URL", "https://domailit.com")            # used in Binance return links
    # Microsoft Store app identity (Partner Center → Product identity → Package Family Name)
    WINDOWS_PACKAGE_FAMILY = os.getenv("WINDOWS_PACKAGE_FAMILY", "DoMailit.DoMailit_adge5cya5y3e4")
    # Where the website's "Contact us" form delivers (an address or alias of an account)
    CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", "").strip().lower()
    CALL_TIMEZONE = os.getenv("CALL_TIMEZONE", "UTC")  # times shown in call emails
    MAX_EXTERNAL_ATTACHMENTS = 25 * 1024 * 1024             # 25 MB total, like Gmail

    FRONTEND_DIR = BASE_DIR / "frontend"
    UPLOAD_DIR = BASE_DIR / "uploads"  # outside the frontend folder, so not public

    # Attachments
    MAX_FILES = 5
    MAX_FILE_SIZE = 10 * 1024 * 1024          # 10 MB per file
    MAX_CONTENT_LENGTH = 55 * 1024 * 1024     # whole request limit
    ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "pdf", "doc", "docx", "txt"}

    # Session cookie settings
    SESSION_COOKIE_HTTPONLY = True            # JavaScript cannot read the login cookie
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = IS_PRODUCTION     # HTTPS-only once deployed
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)


def check_config():
    missing = [name for name in ("SECRET_KEY", "MONGODB_URI") if not getattr(Config, name)]
    if missing:
        raise RuntimeError(
            "Missing settings in .env: " + ", ".join(missing)
            + ". Copy .env.example to .env and fill in the values."
        )