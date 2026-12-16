<p align="center">
  <img src="playstore_icon_512.png" width="96" alt="DoMailit logo">
</p>

<h1 align="center">DoMailit</h1>
<p align="center"><b>Private email with calls built in.</b><br>
A free @domailit.com address without a phone number, on the web, Android and Windows.</p>

<p align="center">
  <a href="https://domailit.com"><b>Live demo: domailit.com</b></a> ·
  <a href="https://domailit.com/developers/docs">Developer docs</a>
</p>

---

## About

Most free email providers ask for a phone number before they create an account. Temporary inboxes cannot send mail, and private paid email needs a card. **DoMailit** gives anyone a real, private mailbox in under a minute with only a username and password. It sends and receives mail with Gmail, Outlook and every other provider, keeps stored mail encrypted, and lets users call each other straight from an email.

Built by **Muhammad Fahad Imtiaz** ([@fahadimtiaz09](https://github.com/fahadimtiaz09), backend and server) and **Nimra Noor** ([@nimranoor27](https://github.com/nimranoor27), frontend and mobile app).

## Screenshots

![Inbox with calls](frontend/screenshots/domailit-inbox-calls.webp)

| Dark mode | Android app | Incoming call |
| --- | --- | --- |
| ![Inbox in dark mode](frontend/screenshots/domailit-inbox-dark-mode.webp) | ![Android inbox](frontend/screenshots/domailit-mobile-inbox.webp) | ![Incoming video call](frontend/screenshots/domailit-incoming-video-call-mobile.webp) |

## Features

- **Free @domailit.com address**: username and password only, no phone number; choose Free or Premium at sign-up
- **Send and receive** with Gmail, Outlook and any provider (SPF, DKIM and DMARC set up)
- **Voice and video calls** from any email between DoMailit users (WebRTC)
- **Scheduled emails**, drafts, folders, stars, search and attachments
- **Encryption at rest**: subjects, bodies and attachments are encrypted with AES-256-GCM
- **Two-step verification**, rate limits, CSRF protection and sign-out of other devices after a password change
- **Privacy controls**: decide who can forward or copy your mail; block and report senders
- **Temporary accounts** that delete themselves after 15 or 30 days
- **Custom domains** (Premium): use addresses on your own domain
- **Continue with DoMailit**: OAuth 2.0 / OpenID Connect sign-in for other websites
- **Admin panel** with user management, reports, payment approval and an audit log
- **Dark mode** on web and mobile; **PWA** installable on Windows

## Tech stack

| Layer | Technology |
| --- | --- |
| Frontend | HTML, CSS, vanilla JavaScript (PWA) |
| Mobile | Flutter (Dart), WebRTC, Firebase Cloud Messaging |
| Backend | Python 3, Flask, Gunicorn |
| Database | MongoDB Atlas (PyMongo), GridFS for files |
| Security | AES-256-GCM (`cryptography`), Werkzeug password hashing, CSRF tokens, security headers |
| Email | Resend (sending API and inbound webhook) |
| Hosting | Linux VPS, Nginx, Let's Encrypt, Cloudflare |

## Folder structure

```
DoMailit/
├── backend/          Flask REST API
│   ├── app.py        app factory, security headers, page routes
│   ├── config.py     settings read from environment variables
│   ├── routes/       one blueprint per feature (auth, messages, domains, premium, admin, oauth, calls …)
│   ├── security.py   sessions, CSRF, rate limits
│   ├── crypto.py     AES-256-GCM encryption at rest
│   └── database.py   MongoDB collections and indexes
├── frontend/         website: HTML pages, CSS and JavaScript
├── mobile/           Flutter app (Android)
├── deploy/           server setup and update scripts
├── tools/            small maintenance scripts
├── .env.example      environment variables without real values
├── LICENSE           MIT
└── README.md
```

## Download

- **Web:** [domailit.com](https://domailit.com)
- **Android:** APK from [domailit.com](https://domailit.com)
- **Windows:** DoMailit on the Microsoft Store

## Installation (local)

**Requirements:** Python 3.11+, a MongoDB database (Atlas free tier works), and optionally a Resend account for outside email.

```bash
# 1. Get the code
git clone https://github.com/fahadimtiaz09/MailSpace.git DoMailit
cd DoMailit

# 2. Create a virtual environment and install packages
cd backend
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

# 3. Configure
cp ../.env.example .env           # then fill in MONGODB_URI, SECRET_KEY, DATA_ENCRYPTION_KEY …

# 4. Run
python app.py
```

Open **http://localhost:5000**. Without `RESEND_API_KEY`, mail between DoMailit users still works; outside email is turned off.

### Mobile app

```bash
cd mobile
flutter pub get
flutter run                       # or: flutter build apk --release
```

### Production

On a Linux server, `deploy/setup_vps.sh` installs Nginx, Gunicorn and HTTPS, and `deploy/update.sh` pulls the latest code and restarts the service.

## Environment variables

All settings live in `backend/.env` (see `.env.example`). The real `.env` file is never committed.

## License

MIT, see [LICENSE](LICENSE).
