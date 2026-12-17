"""The HTTP layer: one pure function `App.handle(method, path, headers, body) -> (status, headers, body)`, so the same code runs behind the local
dev server and (later) a Lambda function URL. Roles are enforced HERE, in the handlers, not in the frontend.

Cache rules (the part that is easy to get wrong):
  PUBLIC endpoints (/api/board, /api/contest, /api/problems/*, static files) ignore cookies completely, never Set-Cookie, and may be cached
    by a shared cache for a few seconds: `Cache-Control: public, max-age=2` (board/contest).
  EVERYTHING ELSE (sessions, personal verdicts, organizer data, every POST) is `Cache-Control: private, no-store` + `Vary: Cookie`, so a CDN
    or proxy must not store it or hand it to someone else.
Access rules: no cookie = 401; wrong role = 403; someone else's submission = 404 (indistinguishable from a missing one)."""
import hashlib
import hmac
import json
import os
import re
import uuid
from typing import Callable, Optional, Tuple

from botocore.exceptions import ClientError

from . import api, contest_api, wire
from .auth import (COOKIE, LOCK_S, MAX_FAILS, SESSION_S, Sessions, check_password, check_username, hash_password, parse_cookies,
                   verify_password)
from .views import submission_view

MAX_BODY = 512 * 1024                 # 64 KB of source can JSON-escape to ~6x; this is generous and bounds memory
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8"), "/favicon.svg": ("favicon.svg", "image/svg+xml"),
          "/home.js": ("home.js", "text/javascript; charset=utf-8"), "/prox.js": ("prox.js", "text/javascript; charset=utf-8"), "/crystal.js": ("crystal.js", "text/javascript; charset=utf-8"), "/home.css": ("home.css", "text/css; charset=utf-8"),
          "/demo-run.json": ("demo-run.json", "application/json"),
          "/fonts/geist-sans-300.woff2": ("fonts/geist-sans-300.woff2", "font/woff2"),
          "/fonts/geist-sans-400.woff2": ("fonts/geist-sans-400.woff2", "font/woff2"),
          "/fonts/geist-sans-600.woff2": ("fonts/geist-sans-600.woff2", "font/woff2"),
          "/fonts/geist-mono-400.woff2": ("fonts/geist-mono-400.woff2", "font/woff2"),
          "/fonts/geist-mono-600.woff2": ("fonts/geist-mono-600.woff2", "font/woff2")}
SECURITY = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}
PUBLIC_CC = "public, max-age=2"
PRIVATE = {"Cache-Control": "private, no-store", "Vary": "Cookie"}


BUSY_MESSAGE = ("The system is busy and did not accept that yet. Press Submit again in a few seconds: it will not be counted twice. "
                "Your code is still in the box.")
from .store import is_throttle as _is_throttle


class Resp(Exception):
    def __init__(self, status, payload, headers=None):
        self.status, self.payload, self.headers = status, payload, headers or {}


def err(status, code, message, headers=None, **extra):
    return Resp(status, {"error": code, "message": message, **extra}, headers)


class App:
    def __init__(self, store, queue, cache, sessions: Sessions, *, contest_id: str, clock: Callable[[], float], statements_dir: str,
                 web_dir: str, dev: bool = False, secure_cookie: bool = True, on_dev_clock: Optional[Callable[[float], None]] = None,
                 config_ttl_s: float = 5.0, reject_ttl_s: float = 2.0, invite_sha256: Optional[str] = None):
        self.invite_sha256 = invite_sha256 and invite_sha256.lower()     # short invite-only demo: sign-up needs the code (only its hash is configured)
        self._invite_fails = []
        self.store, self.queue, self.cache, self.sessions = store, queue, cache, sessions
        self.cid, self.clock, self.statements_dir, self.web_dir = contest_id, clock, statements_dir, web_dir
        self.dev, self.secure_cookie, self.on_dev_clock = dev, secure_cookie, on_dev_clock
        # Short in-process caches so the submit path does not read the database for things that almost never change, and so a flood of
        # refused submissions costs (almost) nothing. Per process (per Lambda environment); 0 disables them.
        self.config_ttl_s, self.reject_ttl_s = config_ttl_s, reject_ttl_s
        self._cache, self._reject, self._clk = {}, {}, __import__("time").monotonic

    def _cached(self, key, load):
        now = self._clk()
        hit = self._cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
        val = load()
        if self.config_ttl_s > 0:
            self._cache[key] = (now + self.config_ttl_s, val)
        return val

    # ------------------------------------------------------------------------------------------------------------------
    def handle(self, method: str, path: str, headers: dict, body: bytes = b"") -> Tuple[int, dict, bytes]:
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        try:
            try:
                status, hdrs, payload = self._route(method.upper(), path.split("?", 1)[0], headers, body)
            except Resp as r:
                status, payload = r.status, r.payload
                hdrs = {**r.headers}
            if isinstance(payload, (dict, list)):
                payload = json.dumps(payload, separators=(",", ":")).encode()
                hdrs.setdefault("Content-Type", "application/json")
            # a response that did not say it is public is private: default-deny for caches
            if "Cache-Control" not in hdrs:
                hdrs.update(PRIVATE)
            return status, {**SECURITY, **hdrs}, payload
        except ClientError as e:
            if _is_throttle(e):                              # DynamoDB refused even after the SDK's retries: tell the client to try again
                return 503, {**SECURITY, **PRIVATE, "Retry-After": "2", "Content-Type": "application/json"}, json.dumps(
                    {"error": "busy", "message": BUSY_MESSAGE, "retry_after_s": 2}).encode()
            import logging
            logging.getLogger("http").exception("unhandled")
            return 500, {**SECURITY, **PRIVATE, "Content-Type": "application/json"}, b'{"error":"internal","message":"Something went wrong on our side."}'
        except Exception:                                    # never leak internals or stack traces
            import logging
            logging.getLogger("http").exception("unhandled")
            return 500, {**SECURITY, **PRIVATE, "Content-Type": "application/json"}, b'{"error":"internal","message":"Something went wrong on our side."}'

    # ------------------------------------------------------------------------------------------------------------------
    def _session(self, headers) -> Optional[dict]:
        return self.sessions.verify(parse_cookies(headers.get("cookie", "")).get(COOKIE), self.clock())

    def _require(self, headers, role: str) -> dict:
        s = self._session(headers)
        if s is None:
            raise err(401, "login_required", "Please sign in.")
        if s["role"] != role:
            raise err(403, "forbidden", "You do not have access to this.")
        return s

    def _json(self, headers, body) -> dict:
        if len(body) > MAX_BODY:
            raise err(413, "body_too_large", "That request is too large.")
        if not headers.get("content-type", "").startswith("application/json"):
            raise err(415, "json_required", "Expected a JSON request.")
        try:
            d = json.loads(body or b"{}")
        except ValueError:
            raise err(400, "bad_json", "Malformed request.")
        if not isinstance(d, dict):
            raise err(400, "bad_json", "Malformed request.")
        return d

    def _csrf(self, headers):
        """State-changing requests must carry a custom header (a cross-site page cannot add one without a CORS preflight we never allow)
        and, if the browser sent an Origin, it must be this site. SameSite=Strict on the cookie is the first wall; this is the second."""
        if headers.get("x-verdict") != "1":
            raise err(403, "csrf", "Missing request header.")
        origin, host = headers.get("origin"), headers.get("host", "")
        if origin and origin.split("://", 1)[-1] != host:
            raise err(403, "csrf", "Cross-site request refused.")

    def _cookie(self, token: str, max_age: int) -> str:
        c = f"{COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={max_age}"
        return c + ("; Secure" if self.secure_cookie else "")

    def _contest(self) -> dict:
        c = self.store.get_contest(self.cid)
        if c is None:
            raise err(404, "no_contest", "No such contest.")
        return c

    # ------------------------------------------------------------------------------------------------------------------
    def _route(self, m, p, h, body):
        if m == "GET" and p in STATIC:
            name, ctype = STATIC[p]
            with open(os.path.join(self.web_dir, name), "rb") as f:
                return 200, {"Content-Type": ctype, "Cache-Control": "public, max-age=60"}, f.read()
        if m == "GET" and re.match(r"^/(fonts|img)/[A-Za-z0-9._-]+$", p):          # fonts and images: a flat whitelist of folders, no path tricks
            ctype = {"woff2": "font/woff2", "svg": "image/svg+xml", "png": "image/png", "webp": "image/webp", "jpg": "image/jpeg"}.get(p.rsplit(".", 1)[-1])
            fp = os.path.join(self.web_dir, p.lstrip("/"))
            if ctype and os.path.isfile(fp):
                with open(fp, "rb") as f:
                    return 200, {"Content-Type": ctype, "Cache-Control": "public, max-age=60"}, f.read()
        if not p.startswith("/api/"):
            raise err(404, "not_found", "Not found.")
        if m == "POST":
            self._csrf(h)

        # ---- public: no cookies read, none set, shared caches allowed -------------------------------------------------
        if (m, p) == ("GET", "/api/contest"):
            c = self._contest()
            return 200, {"Cache-Control": PUBLIC_CC}, {"id": c["id"], "name": c["name"], "start": c["start"], "end": c["end"],
                                                      "freeze_min": c["freeze_min"], "min_interval_s": int(c.get("min_interval_s") or 0), "invite_required": bool(self.invite_sha256), "demo": bool(self.dev), "problems": [{"label": x["label"], "title": x.get("title", x["label"])} for x in c["problems"]]}
        if m == "GET" and p.startswith("/api/problems/"):
            c, label = self._contest(), p.rsplit("/", 1)[1]
            prob = next((x for x in c["problems"] if x["label"] == label), None)
            if prob is None or not re.match(r"^[A-Za-z0-9_-]{1,32}$", prob["problem"]):
                raise err(404, "not_found", "No such problem.")
            with open(os.path.join(self.statements_dir, prob["problem"] + ".md"), encoding="utf-8") as f:
                return 200, {"Cache-Control": PUBLIC_CC}, {"label": label, "title": prob.get("title", label), "statement": f.read(),
                                                          "source_limit_bytes": api.MAX_SOURCE_BYTES}
        if (m, p) == ("GET", "/api/board"):
            return 200, {"Cache-Control": PUBLIC_CC}, self.cache.get("public")

        # ---- dev-only helpers (refuse to exist unless the server was started in dev mode) --------------------------------
        if p.startswith("/api/dev/"):
            if not self.dev:
                raise err(404, "not_found", "Not found.")
            return self._dev(m, p, h, body)

        # ---- accounts and session ------------------------------------------------------------------------------------
        if (m, p) == ("POST", "/api/register"):
            d = self._json(h, body)
            self._check_invite(d.get("invite"))
            user, pw = d.get("username"), d.get("password")
            user = user.strip().lower() if isinstance(user, str) else user
            problem = check_username(user) or check_password(pw, user if isinstance(user, str) else "")
            if problem:
                raise err(400, "invalid_signup", problem)
            taken = err(409, "username_taken", "That username is taken. Choose another.")
            if self.store.get_participant(self.cid, user) or self.store.get_organizer(self.cid, user):      # demo / organizer names are never available
                raise taken
            if not self.store.create_account(user, hash_password(pw), "contestant", self.clock()):          # ALWAYS a contestant, whatever the request says
                raise taken
            return 200, {**PRIVATE, "Set-Cookie": self._cookie(self.sessions.issue(user, "contestant", self.clock()), SESSION_S)}, {"user": user, "role": "contestant"}
        if (m, p) == ("POST", "/api/login"):
            d = self._json(h, body)
            user, pw = d.get("username"), d.get("password")
            user = user.strip().lower() if isinstance(user, str) else ""
            if not isinstance(pw, str) or len(pw) > 128 or not user:
                raise err(400, "bad_request", "Enter your username and password.")
            acct = self.store.get_account(user) if check_username(user) is None else None
            now = self.clock()
            if acct and acct.get("locked_until") and int(acct["locked_until"]) > now:
                wait = int(acct["locked_until"]) - int(now)
                raise err(429, "locked", f"Too many wrong passwords. Try again in {max(1, (wait + 59) // 60)} minute(s).", headers={"Retry-After": str(wait)}, retry_after_s=wait)
            ok, rehash = verify_password(acct["pw_hash"] if acct else None, pw)
            if not ok:
                if acct:
                    self.store.login_failed(user, now, MAX_FAILS, LOCK_S)
                raise err(401, "bad_credentials", "Wrong username or password.")
            if rehash:
                self.store.update_pw_hash(user, hash_password(pw))
            if int(acct.get("fails", 0)) or acct.get("locked_until"):
                self.store.login_ok(user)
            return 200, {**PRIVATE, "Set-Cookie": self._cookie(self.sessions.issue(user, acct["role"], now), SESSION_S)}, {"user": user, "role": acct["role"]}
        if (m, p) == ("POST", "/api/logout"):
            self.sessions.revoke(parse_cookies(h.get("cookie", "")).get(COOKIE))            # the server forgets the session: a copied cookie is dead
            return 200, {**PRIVATE, "Set-Cookie": self._cookie("", 0)}, {"ok": True}
        if (m, p) == ("POST", "/api/enter"):
            s = self._require(h, "contestant")
            self._contest()
            self.store.register(self.cid, s["user"], s["user"])                              # idempotent: a second call is a no-op
            self._cache.pop(("participant", s["user"]), None)
            return 200, {**PRIVATE}, {"entered": True}
        if (m, p) == ("GET", "/api/me"):
            s = self._require_any(h)
            if s["role"] == "organizer":
                who = self.store.get_organizer(self.cid, s["user"])
                if who is None:
                    raise err(401, "login_required", "Please sign in.")
                return 200, {}, {"user": s["user"], "role": "organizer", "name": who["name"], "entered": True, "now": int(self.clock())}
            who = self.store.get_participant(self.cid, s["user"])
            if who is None and self.store.get_account(s["user"]) is None:
                raise err(401, "login_required", "Please sign in.")
            return 200, {}, {"user": s["user"], "role": "contestant", "name": (who or {}).get("name", s["user"]), "entered": who is not None, "now": int(self.clock())}

        # ---- contestant ---------------------------------------------------------------------------------------------
        if (m, p) == ("POST", "/api/submissions"):
            s = self._require(h, "contestant")
            d = self._json(h, body)
            lang, label, source, cid = d.get("lang"), d.get("label"), d.get("source"), d.get("client_id")
            if not isinstance(source, str) or not isinstance(label, str) or lang not in api.LANGS:
                raise err(400, "bad_request", "Choose a problem and a language, and paste your code.")
            n = len(source.encode("utf-8"))
            if n == 0:
                raise err(400, "empty_source", "Your code is empty.")
            if n > api.MAX_SOURCE_BYTES:                     # the PUBLISHED limit, enforced here as well as in the form
                raise err(413, "source_too_large", f"Your code is {n / 1024:.1f} KB; the limit is {api.MAX_SOURCE_BYTES // 1024} KB. Shorten it and submit again.",
                          size_bytes=n, limit_bytes=api.MAX_SOURCE_BYTES)
            if cid is not None and not (isinstance(cid, str) and UUID_RE.match(cid)):
                raise err(400, "bad_request", "Malformed request.")
            if self._cached(("participant", s["user"]), lambda: self.store.get_participant(self.cid, s["user"])) is None:
                raise err(403, "not_entered", "Enter the contest first, then submit.")
            memo = self._reject.get(s["user"])
            if memo and memo[0] > self._clk() and cid not in memo[2]:        # refused a moment ago: refuse again with ZERO database reads
                raise memo[3](memo)                                           # (a retry of an id that was accepted is exempt, it is in memo[2])
            try:
                r = contest_api.submit(self.store, self.queue, contest_id=self.cid, user=s["user"], label=label, lang=lang, source=source,
                                       submission_id=cid, now=self.clock(),
                                       contest=self._cached(("contest",), lambda: self.store.get_contest(self.cid)),
                                       registered=self._cached(("participant", s["user"]), lambda: self.store.get_participant(self.cid, s["user"])) is not None)
            except api.TooManyOutstanding as e:
                if self.reject_ttl_s > 0:
                    self._reject[s["user"]] = (self._clk() + self.reject_ttl_s, e.limit, e.slots, lambda m: self._too_many(len(m[2]), m[1]))
                raise self._too_many(e.count, e.limit)
            except api.TooSoon as e:
                if self.reject_ttl_s > 0:                                                  # memo lasts exactly until the interval is over
                    self._reject[s["user"]] = (self._clk() + e.wait_s, 0, e.ids, lambda m: self._too_soon(max(1, int(m[0] - self._clk() + 0.999))))
                raise self._too_soon(e.wait_s)
            except api.BadRequest as e:
                raise err(400, "rejected", str(e).capitalize() + ".")
            return 202, {}, {"id": r["id"], "created": r["created"]}
        if (m, p) == ("GET", "/api/submissions"):
            s = self._require(h, "contestant")
            return 200, {}, {"submissions": [submission_view(x) for x in self.store.list_user_submissions(self.cid, s["user"], limit=10)]}
        if m == "GET" and p.startswith("/api/submissions/") and p.endswith("/source"):
            s = self._require_any(h)
            sid = p.split("/")[-2]
            meta = self.store.get_meta(sid) if UUID_RE.match(sid) else None
            if meta is None or meta["contest"] != self.cid or s["role"] != "contestant" or meta["user"] != s["user"]:   # OWNER ONLY, same answer for "not yours" and "no such"
                raise err(404, "not_found", "No such submission.")
            source = self.store.get_source(sid)
            if source is None:
                raise err(404, "not_found", "No such submission.")
            return 200, {}, {**submission_view(meta), "source": source}
        if m == "GET" and p.startswith("/api/submissions/"):
            s = self._require_any(h)
            sid = p.rsplit("/", 1)[1]
            meta = self.store.get_meta(sid, consistent=False) if UUID_RE.match(sid) else None   # polling: eventual consistency is fine (0.5 RCU)
            organizer = s["role"] == "organizer"
            if meta is None or meta["contest"] != self.cid or (not organizer and meta["user"] != s["user"]):
                raise err(404, "not_found", "No such submission.")      # same answer for "not yours" and "does not exist"
            return 200, {}, submission_view(meta, include_internal=organizer)

        # ---- organizer ----------------------------------------------------------------------------------------------
        if (m, p) == ("GET", "/api/admin/board"):
            self._require(h, "organizer")
            c = self._contest()
            freeze_start = c["end"] - c["freeze_min"] * 60
            state = {"public_frozen": self.clock() >= freeze_start and not c.get("unfrozen_at"), "unfrozen_at": c.get("unfrozen_at"),
                     "ended": self.clock() >= c["end"]}
            return 200, {}, {"board": self.cache.get("full", admin=True), "public_state": state}
        if (m, p) == ("POST", "/api/admin/unfreeze"):
            self._require(h, "organizer")
            d = self._json(h, body)
            if d.get("confirm") != "unfreeze":
                raise err(400, "confirm_required", 'Send {"confirm": "unfreeze"} to confirm. This cannot be undone.')
            c = self._contest()
            if self.clock() < c["end"]:
                raise err(409, "contest_running", "The contest has not ended yet.")
            if c.get("unfrozen_at"):
                return 200, {}, {"ok": True, "already": True, "unfrozen_at": c["unfrozen_at"]}
            self.store.unfreeze(self.cid, now=self.clock())
            self.cache.invalidate()
            return 200, {}, {"ok": True, "already": False, "unfrozen_at": int(self.clock())}
        raise err(404, "not_found", "Not found.")

    def _check_invite(self, code) -> None:
        """Invite gate for sign-up (login is never gated: only people who got in can have an account). The code is compared by its SHA-256 in constant
        time. Wrong guesses are counted per process (per warm Lambda environment); this is a speed bump, the real protection is a long random code."""
        if not self.invite_sha256:
            return
        now = self._clk()
        self._invite_fails = [t for t in self._invite_fails if now - t < 300]
        if len(self._invite_fails) >= 10:
            raise err(429, "invite_locked", "Too many wrong invite codes. Try again in a few minutes.", headers={"Retry-After": "300"}, retry_after_s=300)
        ok = isinstance(code, str) and 0 < len(code) <= 200 and hmac.compare_digest(hashlib.sha256(code.strip().encode()).hexdigest(), self.invite_sha256)
        if not ok:
            self._invite_fails.append(now)
            raise err(403, "invite_required", "Sign-up needs the invite code from the organizer.")

    @staticmethod
    def _too_soon(wait_s):
        return err(429, "too_soon", f"Please wait {wait_s} more second{'s' if wait_s != 1 else ''} before submitting again. Your code is still in the box.",
                   retry_after_s=wait_s, headers={"Retry-After": str(wait_s)})

    @staticmethod
    def _too_many(count, limit):
        return err(429, "too_many_outstanding",
                   f"You already have {count} submission{'s' if count != 1 else ''} waiting to be judged (the limit is {limit} at a time). "
                   "Wait for a verdict, then submit again. Your code is still in the box.", outstanding=count, limit=limit)

    def _require_any(self, headers) -> dict:
        s = self._session(headers)
        if s is None:
            raise err(401, "login_required", "Please sign in.")
        return s

    # ------------------------------------------------------------------------------------------------------------------
    def _dev(self, m, p, h, body):
        """TEST IDENTITIES ONLY. Exists only when the server is started with --dev on loopback. No passwords: choosing a name signs you in."""
        if (m, p) == ("GET", "/api/dev/identities"):
            parts, _ = self.store.list_participants(self.cid)
            orgs = self.store.list_organizers(self.cid)
            return 200, {**PRIVATE}, {"identities": [{"user": o["user"], "name": o["name"], "role": "organizer"} for o in orgs] +
                                      [{"user": x["user"], "name": x["name"], "role": "contestant"} for x in parts]}
        if (m, p) == ("POST", "/api/dev/login"):
            user = self._json(h, body).get("user")
            org = self.store.get_organizer(self.cid, user) if isinstance(user, str) else None
            who = org or (self.store.get_participant(self.cid, user) if isinstance(user, str) else None)
            if who is None:
                raise err(404, "unknown_identity", "No such test identity.")
            role = "organizer" if org else "contestant"
            return 200, {**PRIVATE, "Set-Cookie": self._cookie(self.sessions.issue(user, role, self.clock()), 8 * 3600)}, {"user": user, "role": role}
        if (m, p) == ("POST", "/api/dev/clock"):
            t = self._json(h, body).get("t")
            if not isinstance(t, (int, float)) or self.on_dev_clock is None:
                raise err(400, "bad_request", "Need a number.")
            self.on_dev_clock(float(t))
            return 200, {**PRIVATE}, {"now": int(self.clock())}
        raise err(404, "not_found", "Not found.")
