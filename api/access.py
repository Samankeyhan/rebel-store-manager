"""Where the app is served and what a request must carry, decided from the request alone (no database).

$REBEL_PUBLIC_URL (for example https://panel.example.ir) is the one setting of an install behind nginx: the app then answers
only at that address, its cookie is Secure and locked to that host, and writes must come from that origin. Without it this is
the laptop: only localhost is answered, and anything that came through a proxy is refused, so an app put on a server without
the setting shows nothing instead of everything. `/health` is the exception, for the tools and for monitoring.
$REBEL_DEV_ORIGINS (for example http://localhost:3000) lets the frontend's development server call the API; ignored when the
public address is set."""

import os
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SAFE_METHODS = frozenset({"GET", "HEAD"})
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]"})
PROXY_HEADERS = ("x-forwarded-for", "x-forwarded-proto", "x-forwarded-host", "forwarded", "x-real-ip")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'; object-src 'none'; base-uri 'self'",
    "Referrer-Policy": "same-origin",
}


def public_origin() -> str | None:
    """$REBEL_PUBLIC_URL as an origin ("https://panel.example.ir"), None on the laptop. Raises ValueError when it is not one."""
    raw = os.environ.get("REBEL_PUBLIC_URL", "").strip()
    if not raw:
        return None
    parts = urlsplit(raw)
    if parts.scheme != "https" or not parts.hostname or parts.path not in ("", "/") or parts.query or parts.username:
        raise ValueError("REBEL_PUBLIC_URL must be the https address of the app and nothing more, like https://panel.example.ir")
    return f"https://{parts.netloc.lower()}"


def dev_origins() -> list[str]:
    if public_origin() is not None:
        return []
    return [o.strip().rstrip("/") for o in os.environ.get("REBEL_DEV_ORIGINS", "").split(",") if o.strip()]


def _hostname(host: str) -> str:
    return host if host.endswith("]") else host.rsplit(":", 1)[0]


def host_allowed(headers: Headers) -> bool:
    host = headers.get("host", "").lower()
    origin = public_origin()
    if origin is not None:
        return host == origin.removeprefix("https://")
    return _hostname(host) in LOCAL_HOSTS and not any(name in headers for name in PROXY_HEADERS)


def origin_allowed(headers: Headers) -> bool:
    """A write comes from the app's own page. Every browser sends `Origin` with a write; without one it is refused."""
    origin = headers.get("origin", "").lower()
    public = public_origin()
    if public is not None:
        return origin == public
    parts = urlsplit(origin)
    return parts.scheme in ("http", "https") and parts.netloc == headers.get("host", "").lower() or origin in dev_origins()


def cookie_is_secure(request: Request) -> bool:
    return public_origin() is not None or request.url.scheme == "https"


def cookie_name(request: Request) -> str:
    """`__Host-` makes the browser refuse the cookie from any other host, a sister site of the same domain included. On the
    laptop a cookie is shared by every port of localhost, so the port is in the name: a practice copy keeps its own login."""
    if public_origin() is not None:
        return "__Host-session"
    host = request.headers.get("host", "")
    port = host.rsplit(":", 1)[1] if ":" in host and not host.endswith("]") else ""
    return f"session_{port}" if port.isdigit() else "session"


def route_path(scope: Scope) -> str:
    """The path inside this app: "/orders" both for the API alone and when it is mounted under /api."""
    path, root = scope["path"], scope.get("root_path", "")
    return path[len(root):] or "/" if root and path.startswith(root) else path


class HostGuard:
    """Outermost on the one-process server: refuses an address the app does not serve and adds the security headers."""

    def __init__(self, app: ASGIApp, open_paths: tuple[str, ...] = ()):
        self.app = app
        self.open_paths = open_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        if scope["path"] not in self.open_paths and not host_allowed(Headers(scope=scope)):
            await PlainTextResponse("This address is not served.", status_code=403)(scope, receive, with_headers)
            return
        await self.app(scope, receive, with_headers)
