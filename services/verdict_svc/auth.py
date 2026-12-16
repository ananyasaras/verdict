"""Accounts and sessions.

PASSWORDS: hashed with argon2id through `argon2-cffi` (a maintained library; its defaults follow RFC 9106's low-memory recommendation). Only the
hash is stored. A hash that is out of date with the library's current parameters is upgraded at the next successful sign-in. Unknown usernames
are verified against a dummy hash so "no such user" and "wrong password" cost the same and read the same.

SESSIONS: server-side. The cookie holds only a random 256-bit token; the database holds a record keyed by SHA-256(token) (so a leaked database
copy does not contain usable cookies) with the user, the role and an expiry. Logout DELETES the record, so a copied cookie stops working at once.
Every sign-in issues a fresh token (no session fixation). Roles come from the ACCOUNT at sign-in time and are never taken from anything the
client sends. Sign-up can only ever create contestants; organizers are created by a separate local command-line tool.

A short in-process cache (cache_s, default off) saves a database read per request: a revoked session is forgotten by THIS process immediately and by
others within cache_s seconds. The cookie is HttpOnly, SameSite=Strict, and Secure unless the server is on loopback."""
import hashlib
import re
import secrets
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

COOKIE = "vsess"
SESSION_S = 8 * 3600
ROLES = ("contestant", "organizer")
USERNAME_RE = re.compile(r"^[a-z0-9_]{3,20}$")
MIN_PASSWORD, MAX_PASSWORD = 8, 128
MAX_FAILS, LOCK_S = 5, 300          # 5 wrong passwords lock that account for 5 minutes

_ph = PasswordHasher()
_dummy = None


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(stored: Optional[str], password: str) -> tuple:
    """(matches, needs_rehash). With stored=None it still does the full work, against a dummy hash, and returns (False, False)."""
    global _dummy
    if stored is None:
        _dummy = _dummy or _ph.hash(secrets.token_urlsafe(16))
        try:
            _ph.verify(_dummy, password)
        except (VerificationError, InvalidHashError):
            pass
        return False, False
    try:
        _ph.verify(stored, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False, False
    return True, _ph.check_needs_rehash(stored)


def check_username(u) -> Optional[str]:
    if not isinstance(u, str) or not USERNAME_RE.match(u):
        return "Choose a username of 3 to 20 characters: lowercase letters, digits and underscores."
    return None


def check_password(pw, username: str = "") -> Optional[str]:
    if not isinstance(pw, str) or not (MIN_PASSWORD <= len(pw) <= MAX_PASSWORD):
        return f"Your password must be {MIN_PASSWORD} to {MAX_PASSWORD} characters."
    if pw.lower() == username:
        return "Your password must not be your username."
    return None


def _key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class MemoryBackend:
    """Session storage for unit tests and throw-away servers. The real one is the Store (same three methods)."""
    def __init__(self):
        self._d = {}

    def put_session(self, key, user, role, created, expires):
        self._d[key] = {"user": user, "role": role, "created": int(created), "expires": int(expires)}

    def get_session(self, key):
        return self._d.get(key)

    def delete_session(self, key):
        self._d.pop(key, None)


class Sessions:
    def __init__(self, backend=None, ttl_s: int = SESSION_S, cache_s: float = 0.0):
        self.backend, self.ttl_s, self.cache_s = backend or MemoryBackend(), ttl_s, cache_s
        self._cache = {}
        self._mono = __import__("time").monotonic

    def issue(self, user: str, role: str, now: float) -> str:
        assert role in ROLES
        token = secrets.token_urlsafe(32)
        self.backend.put_session(_key(token), user, role, now, int(now) + self.ttl_s)
        return token

    def verify(self, token: Optional[str], now: float) -> Optional[dict]:
        if not isinstance(token, str) or not (20 <= len(token) <= 100):
            return None
        key = _key(token)
        hit = self._cache.get(key)
        rec = hit[1] if hit and hit[0] > self._mono() else None
        if rec is None:
            rec = self.backend.get_session(key)
            if rec is None:
                return None
            if self.cache_s > 0:
                self._cache[key] = (self._mono() + self.cache_s, rec)
        if rec["role"] not in ROLES or int(rec["expires"]) <= now:
            self._cache.pop(key, None)
            return None
        return {"user": rec["user"], "role": rec["role"]}

    def revoke(self, token: Optional[str]) -> None:
        if isinstance(token, str) and token:
            key = _key(token)
            self._cache.pop(key, None)
            self.backend.delete_session(key)


def parse_cookies(header: str) -> dict:
    out = {}
    for part in (header or "").split(";"):
        if "=" in part:
            k, v = part.strip().split("=", 1)
            out[k] = v
    return out
