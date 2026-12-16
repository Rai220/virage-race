"""Secret Management contains an Argon2id verifier, never the owner's password."""

import hashlib
import secrets

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

SESSION_MS = 30 * 60 * 1000


def password_hash(password):
    return Argon2id(
        salt=secrets.token_bytes(16), length=32, iterations=3, lanes=1, memory_cost=32768
    ).derive_phc_encoded(password.encode())


def matches(password, verifier):
    if not isinstance(password, str) or not 1 <= len(password) <= 256:
        return False
    try:
        Argon2id.verify_phc_encoded(password.encode(), verifier)
        return True
    except (InvalidKey, UnicodeError):
        return False


def digest(value):
    return hashlib.sha256(value.encode()).digest()


def login(db, now, verifier):
    token = secrets.token_urlsafe(32)
    expires = now + SESSION_MS
    db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
    db.execute("INSERT INTO sessions VALUES (?,?)", (digest(verifier + token), expires))
    return {"token": token, "valid_ms": SESSION_MS}
