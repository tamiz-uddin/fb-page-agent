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
    # Behind Caddy the real client is in X-Forwarded-For; uvicorn is started with
    # --proxy-headers so request.client already reflects it.
    return request.client.host if request.client else "unknown"


def too_many_failures(ip: str) -> bool:
    q = _failures[ip]
    cutoff = time.time() - WINDOW_SECONDS
    while q and q[0] < cutoff:
        q.popleft()
    return len(q) >= MAX_FAILURES


def record_failure(ip: str) -> None:
    _failures[ip].append(time.time())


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
