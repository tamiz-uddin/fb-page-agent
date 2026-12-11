"""Real names and profile pictures of the people who write to the Page.

- Names come from Meta's User Profile API (Messenger PSIDs) or from the
  comment webhook, and are saved on the person and their messages.
- Pictures are not stored: Meta's picture URLs expire, and the dashboard's
  Content Security Policy only allows same-origin images. The server fetches
  the picture on request (cached in memory for a few hours) and serves it
  from /api/people/{id}/avatar.
- Only HTTPS URLs on Meta's own image hosts are fetched.
"""
import logging
import threading
import time
from urllib.parse import urlparse

import httpx

import db
import fb_client

log = logging.getLogger("fb_agent.profiles")

RECHECK_AFTER = 86400           # try again a day later when Meta shared nothing
AVATAR_TTL = 6 * 3600
AVATAR_MAX_BYTES = 2_000_000
_AVATAR_HOSTS = (".fbsbx.com", ".fbcdn.net", ".facebook.com")
_avatars: dict[int, tuple[float, bytes, str] | tuple[float, None, None]] = {}
_lock = threading.Lock()
_http = httpx.Client(timeout=10.0, follow_redirects=True)


def _allowed(url: str) -> bool:
    u = urlparse(url)
    return u.scheme == "https" and bool(u.hostname) and u.hostname.endswith(_AVATAR_HOSTS)


def _lookup(contact: dict) -> dict:
    if contact["platform"] != "facebook":
        return {}
    try:
        return fb_client.user_profile(contact["sender_id"])
    except Exception as exc:
        log.info("No profile for person %s: %s", contact["id"], str(exc)[:160])
        return {}


def refresh(contact: dict, overwrite: bool = False) -> dict:
    """Fetch the person's public name. Keeps a name the owner typed unless `overwrite`."""
    data = _lookup(contact)
    name = (data.get("name") or " ".join(p for p in (data.get("first_name"), data.get("last_name")) if p)).strip()
    fields: dict = {"profile_checked_at": time.time()}
    if name and (overwrite or not contact.get("name")):
        fields["name"] = name[:255]
    updated = db.update_contact(contact["id"], **fields)
    if "name" in fields:
        db.set_sender_name(contact["platform"], contact["sender_id"], fields["name"])
    with _lock:
        _avatars.pop(contact["id"], None)
    return updated


def ensure(platform: str, sender_id: str) -> dict | None:
    """Called for each incoming message: look the person up once (and again daily while unknown)."""
    contact = db.find_contact(platform, sender_id)
    if not contact or contact.get("name"):
        return contact
    checked = contact.get("profile_checked_at")
    if checked and time.time() - checked < RECHECK_AFTER:
        return contact
    return refresh(contact)


def backfill() -> None:
    for contact in db.contacts_without_profile():
        refresh(contact)


def avatar(contact: dict) -> tuple[bytes, str] | None:
    """The person's current profile picture, or None."""
    now = time.time()
    with _lock:
        hit = _avatars.get(contact["id"])
    if hit and now - hit[0] < AVATAR_TTL:
        return (hit[1], hit[2]) if hit[1] is not None else None
    result = None
    url = _lookup(contact).get("profile_pic")
    if url and _allowed(url):
        try:
            resp = _http.get(url)
            ctype = resp.headers.get("content-type", "").split(";")[0]
            if (resp.status_code == 200 and ctype.startswith("image/") and _allowed(str(resp.url))
                    and len(resp.content) <= AVATAR_MAX_BYTES):
                result = (resp.content, ctype)
        except httpx.HTTPError as exc:
            log.info("Profile picture for person %s failed: %s", contact["id"], type(exc).__name__)
    with _lock:
        if len(_avatars) > 1000:
            _avatars.clear()
        _avatars[contact["id"]] = (now, *result) if result else (now, None, None)
    return result


_images: dict[str, tuple[float, bytes, str]] = {}
IMAGE_MAX_BYTES = 5_000_000


def fetch_image(url: str) -> tuple[bytes, str] | None:
    """A Facebook-hosted picture (Page photo, post image) for the dashboard, which may only load
    images from its own address. Only https URLs on Facebook's image hosts; redirects are not followed."""
    if not _allowed(url):
        return None
    now = time.time()
    with _lock:
        hit = _images.get(url)
    if hit and now - hit[0] < AVATAR_TTL:
        return hit[1], hit[2]
    try:
        resp = httpx.get(url, timeout=10.0, follow_redirects=False)
    except httpx.HTTPError:
        return None
    ctype = resp.headers.get("content-type", "").split(";")[0]
    if resp.status_code != 200 or not ctype.startswith("image/") or len(resp.content) > IMAGE_MAX_BYTES:
        return None
    with _lock:
        if len(_images) > 300:
            _images.clear()
        _images[url] = (now, resp.content, ctype)
    return resp.content, ctype
