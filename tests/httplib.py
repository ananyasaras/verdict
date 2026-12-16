import http.client
import json
from urllib.parse import urlparse


class Client:
    """Tiny cookie-keeping HTTP client (a browser stand-in for API tests). Sends the CSRF header unless told not to."""
    def __init__(self, url):
        u = urlparse(url); self.host, self.port = u.hostname, u.port
        self.cookie = None

    def req(self, method, path, body=None, headers=None, csrf=True, raw=None, cookie=True):
        h = dict(headers or {})
        if csrf:
            h.setdefault("X-Verdict", "1")
        if cookie and self.cookie:
            h["Cookie"] = self.cookie
        data = raw
        if body is not None:
            data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
        c = http.client.HTTPConnection(self.host, self.port, timeout=30)
        try:
            c.request(method, path, body=data, headers=h)
            r = c.getresponse(); payload = r.read()
            hdrs = {k.lower(): v for k, v in r.getheaders()}
        finally:
            c.close()
        try:
            js = json.loads(payload)
        except ValueError:
            js = None
        return r.status, hdrs, js, payload

    def login(self, user):
        s, h, js, _ = self.req("POST", "/api/dev/login", {"user": user})
        assert s == 200, js
        self.cookie = h["set-cookie"].split(";")[0]
        return self
