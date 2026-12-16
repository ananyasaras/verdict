"""Sessions and roles for the LOCAL build. Real sign-in (Cognito) needs the owner's approval, so it is NOT built; this module is the seam it
would plug into: anything that can turn a login into (user, role) can issue the same signed cookie.

Cookie = base64url(JSON{u, role, exp}) + "." + HMAC-SHA256. HttpOnly (page scripts cannot read it), SameSite=Strict (not sent on
cross-site requests), Secure unless the server is on loopback. Stateless, so it cannot be revoked before `exp` (8 h); a real deployment
would need a deny-list or short expiry. The signing secret is random per process and never stored: restarting logs everyone out."""
import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Optional

COOKIE = "vsess"
SESSION_S = 8 * 3600
ROLES = ("contestant", "organizer")


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class Sessions:
    def __init__(self, secret: Optional[bytes] = None):
        self._secret = secret or secrets.token_bytes(32)

    def issue(self, user: str, role: str, now: float) -> str:
        assert role in ROLES
        body = _b64(json.dumps({"u": user, "role": role, "exp": int(now) + SESSION_S}, separators=(",", ":")).encode())
        return body + "." + _b64(hmac.new(self._secret, body.encode(), hashlib.sha256).digest())

    def verify(self, token: Optional[str], now: float) -> Optional[dict]:
        try:
            body, sig = (token or "").split(".")
            if not hmac.compare_digest(_b64(hmac.new(self._secret, body.encode(), hashlib.sha256).digest()), sig):
                return None
            d = json.loads(_unb64(body))
            if d["role"] not in ROLES or not isinstance(d["u"], str) or d["exp"] <= now:
                return None
            return {"user": d["u"], "role": d["role"]}
        except Exception:
            return None


def parse_cookies(header: str) -> dict:
    out = {}
    for part in (header or "").split(";"):
        if "=" in part:
            k, v = part.strip().split("=", 1)
            out[k] = v
    return out
