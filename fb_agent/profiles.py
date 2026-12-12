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
from urllib.parse import urljoin, urlparse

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


def _allowed(url: str) -> bool:
    u = urlparse(url)
    return u.scheme == "https" and bool(u.hostname) and u.hostname.endswith(_AVATAR_HOSTS)


class _Blocked(Exception):
    """The image download was aborted (too large, or redirected off Meta)."""


class _TooLarge(_Blocked):
    pass


def _check_redirect(resp: httpx.Response) -> None:
    """Refuse to follow a redirect off Meta's image hosts (the request to the
    redirect target must not happen at all, not just be discarded after)."""
    if resp.is_redirect:
        location = resp.headers.get("location")
        if location and not _allowed(urljoin(str(resp.url), location)):
            raise _Blocked("redirect off Meta image hosts")


class _CappedClient(httpx.Client):
    """An httpx client whose get() streams the body and never buffers more
    than max_bytes, instead of downloading the whole image and only then
    checking its size. Non-200, non-image, or redirected-off-Meta responses
    are returned with an empty body without downloading it at all."""

    def get(self, url, *, max_bytes: int = AVATAR_MAX_BYTES, **kwargs) -> httpx.Response:  # type: ignore[override]
        with self.stream("GET", url, **kwargs) as resp:
            ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            headers = {k: v for k, v in resp.headers.items()
                       if k.lower() not in ("content-length", "content-encoding")}
            if resp.status_code != 200 or not ctype.startswith("image/") or not _allowed(str(resp.url)):
                return httpx.Response(resp.status_code, headers=headers, content=b"", request=resp.request)
            declared = resp.headers.get("content-length")
            try:
                if declared is not None and int(declared) > max_bytes:
                    raise _TooLarge
            except ValueError:
                pass  # an unparsable length is caught by the streaming cap below
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_bytes(65_536):
                total += len(chunk)
                if total > max_bytes:
                    raise _TooLarge
                chunks.append(chunk)
            return httpx.Response(resp.status_code, headers=headers,
                                  content=b"".join(chunks), request=resp.request)


# trust_env=False: an ambient proxy env var must not reroute (or, if
# malformed, crash) image fetches.
_http = _CappedClient(timeout=10.0, follow_redirects=True, trust_env=False,
                      event_hooks={"response": [_check_redirect]})
_image_http = _CappedClient(timeout=10.0, follow_redirects=False, trust_env=False)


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
    parts = [str(data[k]) for k in ("first_name", "last_name") if data.get(k)]
    name = (str(data["name"]) if data.get("name") else " ".join(parts)).strip()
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
        except (httpx.HTTPError, _Blocked) as exc:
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
        resp = _image_http.get(url, max_bytes=IMAGE_MAX_BYTES)
    except (httpx.HTTPError, _Blocked):
        return None
    ctype = resp.headers.get("content-type", "").split(";")[0]
    if resp.status_code != 200 or not ctype.startswith("image/") or len(resp.content) > IMAGE_MAX_BYTES:
        return None
    with _lock:
        if len(_images) > 300:
            _images.clear()
        _images[url] = (now, resp.content, ctype)
    return resp.content, ctype
