"""Runs before anything reads a request body: who is asking, may they, and how big is it."""
import json
import time
from collections import deque
from urllib.parse import urlsplit
from http.cookies import CookieError, SimpleCookie

COOKIE = "clips_key"
MAX_BODY = 20 * 1024 * 1024
MAX_SMALL_BODY = 16 * 1024
PUBLIC = {"/", "/add", "/health", "/api/pair", "/manifest.webmanifest", "/favicon.ico"}
UPLOADS = {"/api/clips", "/share"}
ADD_ONLY = {("POST", "/api/clips"), ("GET", "/api/me")}

HEADERS = [
    (b"content-security-policy", b"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; "
                                 b"connect-src 'self'; manifest-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (b"x-robots-tag", b"noindex, nofollow"),
    (b"strict-transport-security", b"max-age=31536000"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
]


class TooBig(Exception):
    pass


class Throttle:
    """At most `limit` hits per `window` seconds for each key."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window, self.hits = limit, window, {}

    def full(self, key) -> bool:
        q = self.hits.setdefault(key, deque())
        while q and q[0] < time.monotonic() - self.window:
            q.popleft()
        return len(q) >= self.limit

    def hit(self, key):
        self.hits.setdefault(key, deque()).append(time.monotonic())


class Guard:
    def __init__(self, app, get_store, admin_token: str):
        self.app, self.get_store, self.admin_token = app, get_store, admin_token
        self.uploads = Throttle(60, 60)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            if scope["type"] == "lifespan":
                await self.app(scope, receive, send)
            return   # no websockets here

        headers = {}
        for k, v in scope["headers"]:
            headers.setdefault(k.decode("latin-1").lower(), v.decode("latin-1"))
        method, path = scope["method"], scope["path"]
        started = False

        async def send_safe(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                names = {k.lower() for k, _ in message.get("headers", [])}
                extra = [h for h in HEADERS if h[0] not in names]
                if b"cache-control" not in names:
                    extra.append((b"cache-control", b"no-store"))
                message = {**message, "headers": list(message.get("headers", [])) + extra}
            await send(message)

        async def refuse(status: int, text: str):
            body = json.dumps({"error": text}).encode()
            await send_safe({"type": "http.response.start", "status": status, "headers": [
                (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), (b"connection", b"close")]})
            await send_safe({"type": "http.response.body", "body": body})

        device = None
        if path.startswith("/admin/"):
            # Only for commands run inside the container; never through the tunnel.
            import hmac
            if "cf-ray" in headers or not hmac.compare_digest(headers.get("x-admin-token", "").encode(), self.admin_token.encode()):
                return await refuse(404, "Not found")
        elif not (path in PUBLIC or path.startswith("/static/")):
            key, by_cookie = self._key(headers)
            device = self.get_store().device(key) if key else None
            if not device:
                return await refuse(401, "This device is not connected to Clips.")
            if device["scope"] != "full" and (method, path) not in ADD_ONLY:
                return await refuse(403, "This device can only send clips.")
            if by_cookie and method not in ("GET", "HEAD") and not self._same_site(path, headers):
                return await refuse(403, "Request came from another site.")

        limit = MAX_BODY if path in UPLOADS or path.startswith("/admin/") else MAX_SMALL_BODY
        if path in UPLOADS and method == "POST":
            if self.uploads.full(device["id"]):
                return await refuse(429, "Too many clips at once. Try again in a minute.")
            self.uploads.hit(device["id"])
        length = headers.get("content-length", "0")
        if not length.isdigit() or int(length) > limit:
            return await refuse(413, "That is too big (limit 20 MB).")

        seen = 0

        async def receive_counted():
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    raise TooBig
            return message

        scope.setdefault("state", {})["device"] = device
        try:
            await self.app(scope, receive_counted, send_safe)
        except TooBig:
            if not started:
                await refuse(413, "That is too big (limit 20 MB).")

    @staticmethod
    def _key(headers):
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip(), False
        try:
            morsel = SimpleCookie(headers.get("cookie", "")).get(COOKIE)
        except CookieError:
            morsel = None
        return (morsel.value if morsel else ""), True

    @staticmethod
    def _same_site(path, headers):
        # The cookie is SameSite=Lax, so other sites cannot post with it anyway. This is the second lock.
        # Android's share sheet opens /share itself, which browsers report as "none".
        site = headers.get("sec-fetch-site")
        if site:
            return site == "same-origin" or (path == "/share" and site == "none")
        origin = headers.get("origin")
        return bool(origin) and urlsplit(origin).netloc == headers.get("host", "")
