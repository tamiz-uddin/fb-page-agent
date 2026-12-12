"""Dashboard login: one admin account, scrypt password hash, signed session cookie.

Create the hash for .env:
    .venv/bin/python auth.py hash
Turn off two-step sign-in (lost phone and recovery codes):
    .venv/bin/python auth.py disable-2fa
"""
import base64
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

_N, _R, _P = 2**14, 8, 1
_failures: dict[str, deque] = defaultdict(deque)
MAX_FAILURES, WINDOW_SECONDS = 5, 15 * 60
_MAX_TRACKED_IPS = 10_000  # bound memory if failures arrive from many addresses


def constant_time_equals(a: object, b: object) -> bool:
    """hmac.compare_digest for text of any alphabet.

    compare_digest raises TypeError on non-ASCII str, so a login username or
    webhook verify token with e.g. Bangla characters used to 500 instead of
    simply not matching. Compare the UTF-8 bytes instead. Non-strings never
    match (they are not valid usernames/tokens).
    """
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    b64 = lambda b: base64.b64encode(b).decode()
    return f"scrypt:{_N}:{_R}:{_P}:{b64(salt)}:{b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, digest_b64 = stored.split(":")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest_b64)
        digest = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt_b64), n=int(n), r=int(r), p=int(p)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


def client_ip(request: Request) -> str:
    # Never read X-Forwarded-For here: a client can put anything in it.
    # Uvicorn is started with --proxy-headers and --forwarded-allow-ips limited
    # to loopback/private proxy addresses (see Dockerfile / DEPLOY.md), so it
    # only rewrites request.client from X-Forwarded-For when the immediate peer
    # is a trusted proxy, walking the chain from the right (the address the
    # nearest proxy appended) to the first untrusted address. A spoofed first
    # entry therefore cannot rotate the address the login lockout keys on.
    # Direct local development (no proxy headers) gives the real peer address.
    return request.client.host if request.client else "unknown"


def _prune(ip: str, now: float) -> deque:
    q = _failures[ip]
    cutoff = now - WINDOW_SECONDS
    while q and q[0] < cutoff:
        q.popleft()
    if not q:
        _failures.pop(ip, None)
    return q


def too_many_failures(ip: str) -> bool:
    return len(_prune(ip, time.time())) >= MAX_FAILURES


def record_failure(ip: str) -> None:
    now = time.time()
    if len(_failures) >= _MAX_TRACKED_IPS and ip not in _failures:
        # Drop expired entries first; if still full, forget the oldest queues
        # rather than growing without bound under a distributed guessing run.
        for tracked in list(_failures):
            _prune(tracked, now)
        while len(_failures) >= _MAX_TRACKED_IPS:
            _failures.pop(next(iter(_failures)), None)
    _prune(ip, now)
    _failures[ip].append(now)


def clear_failures(ip: str) -> None:
    _failures.pop(ip, None)


def require_user(request: Request) -> str:
    user = request.session.get("user")
    if not user:
        raise HTTPException(status_code=401, detail="Not signed in")
    return user


if __name__ == "__main__":
    import getpass
    import sys

    if sys.argv[1:] == ["disable-2fa"]:
        # For a lost phone and no recovery codes. Needs shell access to the server.
        import db
        import security

        db.init()
        security.disable()
        print("Two-step sign-in is off. Sign in with the password and turn it on again in Settings.")
        raise SystemExit(0)
    if sys.argv[1:] != ["hash"]:
        raise SystemExit("usage: python auth.py hash | disable-2fa")
    pw = getpass.getpass("New dashboard password: ")
    if len(pw) < 12:
        raise SystemExit("Use at least 12 characters.")
    if pw != getpass.getpass("Repeat: "):
        raise SystemExit("Passwords do not match.")
    print("ADMIN_PASSWORD_HASH=" + hash_password(pw))
