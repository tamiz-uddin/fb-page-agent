"""Public pages Meta requires before an app can go Live: privacy policy, terms,
data deletion instructions, and the data deletion request callback.

The text describes only what this tool actually does. The operator's details
(name, contact email, country) come from the dashboard (Settings > General).
This is a starting point, not legal advice: have it reviewed for your situation.

Data deletion callback (Meta: "Data Deletion Request Callback"):
- POST with form field signed_request = base64url(signature) "." base64url(payload)
- signature = HMAC-SHA256(payload as sent, app secret); compared in constant time
- answer {"url": <status page>, "confirmation_code": <code>}
The payload's user_id is an app-scoped ID from Facebook Login. Messenger senders
are stored by Page-scoped ID, so the two usually differ: the request is recorded
and any data stored under that ID is deleted; other requests are handled by the
owner from the People page (Forget).
"""
import base64
import datetime
import hashlib
import hmac
import html
import json
import secrets
import time

import ai_provider
import db
from config import settings

FIELDS = ("operator_name", "contact_email", "country")
MAX_REQUESTS = 500


def details() -> dict:
    try:
        stored = json.loads(db.get_setting("legal", "{}") or "{}")
    except ValueError:
        stored = {}
    if not isinstance(stored, dict):
        stored = {}
    return {k: (str(stored.get(k) or "")).strip() for k in FIELDS} | {"updated_at": stored.get("updated_at")}


def save(values: dict) -> dict:
    current = details()
    for key in FIELDS:
        if key in values and values[key] is not None:
            current[key] = str(values[key]).strip()[:200]
    current["updated_at"] = time.time()
    db.set_setting("legal", json.dumps(current))
    return details()


def ready() -> bool:
    d = details()
    return bool(d["operator_name"] and d["contact_email"])


_STYLE = """body{font:16px/1.6 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:46rem;margin:2.5rem auto;
padding:0 1.25rem;color:#1d2433;background:#fff}h1{font-size:1.7rem;margin-bottom:.2rem}h2{font-size:1.15rem;margin-top:2rem}
.muted{color:#5b6475;font-size:.9rem}code{background:#f1f3f7;padding:.1rem .35rem;border-radius:4px}
nav a{margin-right:1rem;color:#2856d8}"""


def _page(title: str, body: str) -> str:
    d = details()
    who = html.escape(d["operator_name"] or "The operator of this service")
    return (f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,"
            f"initial-scale=1'><title>{html.escape(title)}</title><style>{_STYLE}</style></head><body>"
            f"<nav><a href=/privacy>Privacy</a><a href=/terms>Terms</a><a href=/data-deletion>Data deletion</a></nav>"
            f"<h1>{html.escape(title)}</h1><p class=muted>{who}"
            f"{' · last updated ' + _date(d['updated_at']) if d['updated_at'] else ''}</p>{body}</body></html>")


def _date(ts: float) -> str:
    try:
        return datetime.datetime.fromtimestamp(float(ts), settings.tzinfo).strftime("%d %B %Y").lstrip("0")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _contact() -> str:
    email = details()["contact_email"]
    if not email:
        return "the Page's Messenger inbox"
    e = html.escape(email)
    return f"<a href='mailto:{e}'>{e}</a>"


def privacy_html() -> str:
    d = details()
    who = html.escape(d["operator_name"] or "the operator")
    ai = html.escape(ai_provider.PROVIDERS[ai_provider.current().provider]["label"])
    country = f" The operator is based in {html.escape(d['country'])}." if d["country"] else ""
    return _page("Privacy Policy", f"""
<p>This policy explains how {who} ("we") handles information when you message or comment on our Facebook Page.
Replies are prepared by an automated assistant that we run and supervise.{country}</p>
<h2>What we collect</h2>
<ul><li>Messages you send to our Page (including voice notes and images) and comments you post on our Page's posts. If voice/image understanding is enabled, a voice note is transcribed and an image is described by the AI service below; only that text is kept, never the audio or image itself.</li>
<li>Your public name and profile picture as provided by Facebook, and the ID Facebook assigns to you for our Page.</li>
<li>Short notes our assistant keeps to remember the conversation (for example an order you mentioned).
It never records health, religion, politics, sexuality, ethnicity, payment or card details, passwords,
government ID numbers or exact home addresses.</li></ul>
<h2>How we use it</h2>
<p>Only to read and answer your messages and comments, to keep the conversation consistent, and to moderate spam
on our Page. We do not sell your information or use it for advertising.</p>
<h2>Who processes it</h2>
<ul><li><b>Meta</b> (Facebook and Messenger), which delivers the messages.</li>
<li><b>{ai}</b>, the AI service that drafts replies. Message text and the context needed to answer are sent to it. If voice transcription is enabled, voice notes are also sent to the transcription service the operator configured, and images to the AI service for description.</li>
<li>If enabled, <b>Telegram</b>, which shows us notifications so a person can approve or write replies.</li>
<li>The <b>hosting provider</b> of our server, where the information above is stored. It provides the server only
and does not use the information.</li></ul>
<h2>How long we keep it</h2>
<p>Messages and comments are deleted automatically after {settings.retention_days} days. Notes about a person are
deleted when they have not been in contact for that period, or sooner on request.</p>
<h2>Your choices</h2>
<p>You can ask what we hold about you, or ask us to delete it, at any time: see <a href=/data-deletion>Data
deletion</a> or contact {_contact()}. You can also stop messaging the Page at any time.</p>
<h2>Security</h2>
<p>Data is stored on a server we control, protected by HTTPS, a password and two-step sign-in. Access keys are
stored encrypted.</p>
<h2>Contact</h2><p>{_contact()}</p>""")


def terms_html() -> str:
    who = html.escape(details()["operator_name"] or "the operator")
    return _page("Terms of Service", f"""
<p>These terms apply when you interact with the Facebook Page run by {who}.</p>
<h2>Automated replies</h2>
<p>Some replies are written by an automated assistant that we supervise. It may make mistakes. Prices, availability
and other commitments are only binding once confirmed by us. If you ask, we will tell you whether you are talking to
the assistant.</p>
<h2>Acceptable use</h2>
<p>Do not send spam, scams, abuse or illegal content. We may hide such comments and stop replying.</p>
<h2>Facebook's terms</h2>
<p>Your use of Facebook and Messenger is also governed by Meta's own terms and policies.</p>
<h2>Changes and contact</h2>
<p>We may update these terms; the date above shows the latest version. Questions: {_contact()}.</p>""")


def deletion_html(code: str | None = None) -> str:
    status = ""
    if code:
        # Encode before comparing: a non-ASCII ?code= must not 500.
        req = next((r for r in _requests()
                    if isinstance(r, dict) and hmac.compare_digest(
                        str(r.get("code") or "").encode(), code.encode())), None)
        status = ("<p><b>Request not found.</b> Check the confirmation code.</p>" if not req else
                  f"<p><b>Request {html.escape(str(req.get('code') or ''))}</b> "
                  f"received {_date(req.get('at') or 0)}: "
                  f"{html.escape(str(req.get('status') or ''))}.</p>")
    return _page("Data Deletion", f"""{status}
<p>You can ask us to delete everything we hold about you: your messages and comments to our Page, your name and
picture as stored by us, and any notes our assistant kept.</p>
<h2>How to ask</h2>
<ol><li>Send our Page a message saying <code>delete my data</code>, or</li>
<li>contact {_contact()} with the name on your Facebook profile.</li></ol>
<p>We delete the data within 30 days and confirm when it is done. Data already deleted automatically after
{settings.retention_days} days needs no request.</p>
<p>If you removed this app from your Facebook settings, Facebook sends us a deletion request automatically and
gives you a confirmation code; you can check its status at
<code>/data-deletion?code=YOUR-CODE</code>.</p>""")


class SignedRequestError(ValueError):
    pass


def _b64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def parse_signed_request(signed_request: str) -> dict:
    if not isinstance(signed_request, str):
        raise SignedRequestError("malformed")
    try:
        encoded_sig, payload = signed_request.split(".", 1)
        sig = _b64(encoded_sig)
        data = json.loads(_b64(payload))
    except (ValueError, json.JSONDecodeError):
        raise SignedRequestError("malformed") from None
    if not isinstance(data, dict):
        # A signed payload that is a list/string/number is not a deletion
        # request; reject it instead of crashing on data.get(...).
        raise SignedRequestError("malformed")
    if str(data.get("algorithm", "")).upper() != "HMAC-SHA256":
        raise SignedRequestError("unsupported algorithm")
    expected = hmac.new(settings.app_secret.encode(), payload.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected):
        raise SignedRequestError("bad signature")
    return data


def _requests() -> list[dict]:
    try:
        stored = json.loads(db.get_setting("deletion_requests", "[]") or "[]")
    except ValueError:
        return []
    return [r for r in stored if isinstance(r, dict)] if isinstance(stored, list) else []


def handle_callback(signed_request: str, base_url: str) -> dict:
    data = parse_signed_request(signed_request)
    raw_user_id = data.get("user_id")
    user_id = str(raw_user_id) if isinstance(raw_user_id, (str, int)) else ""
    removed = 0
    if user_id:
        for platform in ("facebook", "instagram"):
            contact = db.find_contact(platform, user_id)
            if contact:
                db.delete_contact(contact["id"])
                removed += 1
    code = secrets.token_hex(6)
    status = "data stored under this ID was deleted" if removed else "no data was stored under this ID"
    # Only the code, time and outcome are kept: never the user ID.
    reqs = ([{"code": code, "at": time.time(), "status": status}] + _requests())[:MAX_REQUESTS]
    db.set_setting("deletion_requests", json.dumps(reqs))
    return {"url": f"{base_url.rstrip('/')}/data-deletion?code={code}", "confirmation_code": code}
