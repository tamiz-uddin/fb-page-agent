"""Two-step sign-in: authenticator-app codes (TOTP, RFC 6238) plus one-time recovery codes.

State lives in the settings table:
- totp_secret / totp_pending: encrypted with a key derived from SESSION_SECRET,
  so a copy of the database or a backup alone does not reveal them.
- recovery_codes: SHA-256 hashes only; each code works once.

If SESSION_SECRET changes, the stored secret can no longer be read. The
server owner can then switch two-step sign-in off with:
    .venv/bin/python auth.py disable-2fa
"""
import base64
import hashlib
import hmac
import json
import secrets
import threading
import time

import pyotp
import segno
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

import db
from config import settings

ISSUER = "Page Agent"
RECOVERY_CODE_COUNT = 10
_K_SECRET, _K_PENDING, _K_CODES = "totp_secret", "totp_pending", "recovery_codes"

_lock = threading.Lock()
_last_step: int | None = None  # last accepted TOTP time step: a code works once


def _fernet(purpose: bytes = b"totp") -> Fernet:
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"page-agent/settings/v1", info=purpose).derive(
        settings.session_secret.encode()
    )
    return Fernet(base64.urlsafe_b64encode(key))


def _encrypt(value: str, purpose: bytes = b"totp") -> str:
    return _fernet(purpose).encrypt(value.encode()).decode()


def _decrypt(value: str, purpose: bytes = b"totp") -> str | None:
    try:
        return _fernet(purpose).decrypt(value.encode()).decode()
    except InvalidToken:
        return None


def encrypt_secret(value: str) -> str:
    """Encrypt a stored credential (API keys saved from the dashboard)."""
    return _encrypt(value, b"api-keys")


def decrypt_secret(value: str) -> str | None:
    return _decrypt(value, b"api-keys")


def _hash_code(code: str) -> str:
    return hashlib.sha256(_normalise(code).encode()).hexdigest()


def _normalise(code: str) -> str:
    return "".join(ch for ch in code.lower() if ch.isalnum())


# --------------------------------------------------------------------------- state


def enabled() -> bool:
    return bool(db.get_setting(_K_SECRET))


def recovery_codes_left() -> int:
    return len(json.loads(db.get_setting(_K_CODES, "[]")))


def _new_recovery_codes() -> list[str]:
    codes = [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(RECOVERY_CODE_COUNT)]
    db.set_setting(_K_CODES, json.dumps([_hash_code(c) for c in codes]))
    return codes


# --------------------------------------------------------------------------- setup


def begin_setup(username: str) -> dict:
    """New pending secret; becomes active only after confirm_setup() sees a valid code."""
    secret = pyotp.random_base32()
    db.set_setting(_K_PENDING, _encrypt(secret))
    uri = pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name=ISSUER)
    qr = segno.make(uri, error="m").svg_data_uri(scale=5, border=2, dark="#0b0d11", light="#ffffff")
    return {"secret": secret, "otpauth_uri": uri, "qr_svg": qr}


def confirm_setup(code: str) -> list[str] | None:
    """Activate the pending secret if `code` matches it. Returns the recovery codes (shown once)."""
    pending = db.get_setting(_K_PENDING)
    secret = _decrypt(pending) if pending else None
    if not secret or not _check_totp(secret, code):
        return None
    db.set_setting(_K_SECRET, _encrypt(secret))
    db.delete_setting(_K_PENDING)
    return _new_recovery_codes()


def disable() -> None:
    for key in (_K_SECRET, _K_PENDING, _K_CODES):
        db.delete_setting(key)


def regenerate_recovery_codes() -> list[str]:
    return _new_recovery_codes()


# --------------------------------------------------------------------------- verification


def _check_totp(secret: str, code: str) -> bool:
    global _last_step
    code = _normalise(code)
    if not (len(code) == 6 and code.isdigit()):
        return False
    totp = pyotp.TOTP(secret)
    now = time.time()
    with _lock:
        for offset in (-1, 0, 1):  # allow 30 s of clock drift either way
            step = int(now // totp.interval) + offset
            if hmac.compare_digest(totp.at(step * totp.interval), code):
                if _last_step is not None and step <= _last_step:
                    return False  # replay of a code already used
                _last_step = step
                return True
    return False


def verify(code: str) -> bool:
    """A current authenticator code, or an unused recovery code (which is then used up)."""
    stored = db.get_setting(_K_SECRET)
    if not stored:
        return False
    secret = _decrypt(stored)
    if secret and _check_totp(secret, code):
        return True
    with _lock:
        hashes_left = json.loads(db.get_setting(_K_CODES, "[]"))
        h = _hash_code(code)
        match = next((x for x in hashes_left if hmac.compare_digest(x, h)), None)
        if match is None:
            return False
        hashes_left.remove(match)
        db.set_setting(_K_CODES, json.dumps(hashes_left))
        return True
