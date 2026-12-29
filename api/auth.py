"""Who may do what, for the whole API, decided in one place in front of the router: a new route is closed until someone is
logged in, and a write is closed to a role without `write`, without the route doing anything.

`authorize` is the rule. In this order: the address (api/access.py), the origin of a write, the session (cookie), the CSRF
header of a write, a one-time password (opens only the change of password), the role (db/users.py ROLES), and for a write
the version of the screens it comes from (SCREENS_VERSION):
  GET / HEAD       `read`           anything else  `write`          /users...  `manage_users`
TOKEN_ONLY is Sazito's webhook: a program, with a secret token of its own instead of a session (and no Origin, as no page sends it).
OPEN needs no session. OWN_ACCOUNT is every logged-in user's own business, whatever the role.
The user's name becomes the audit actor of everything the request writes (`db.audit.current_actor`).
A GET cannot write even by mistake: `api.deps.get_db` hands it a read-only connection."""

import logging
import sqlite3
from typing import Callable

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.access import SAFE_METHODS, cookie_name, host_allowed, origin_allowed, route_path
from api.deps import db_path
from api.sazito_pull import webhook_token_ok
from db import users
from db.audit import current_actor
from db.connection import get_connection
from db.errors import AppError, ConflictError, ErrorCode, LoginError, NotAllowedError
from db.sessions import csrf_token, session_user

log = logging.getLogger("rebel.auth")

CSRF_HEADER = "x-csrf-token"

# Which screens a write comes from (frontend/lib/session.ts sends the same number). A tab left open over an update keeps running
# the old screens; version 1 (no header) typed ink in litres and shrink wrap in kilograms (migration 023). Raise the number only
# when what old screens send would be read wrongly, not with every release.
SCREENS_HEADER = "x-screens-version"
SCREENS_VERSION = "2"
# In Persian, against the habit of api/: old screens do not know the code and show the message as it is.
SCREENS_OUTDATED_MESSAGE = "برنامه به‌روز شده است و این صفحه هنوز نسخهٔ قبلی است. چیزی ثبت نشد؛ صفحه را تازه کنید و دوباره وارد کنید."

HEALTH = ("GET", "/health")
LOGIN = ("POST", "/auth/login")
OPEN = frozenset({HEALTH, LOGIN})
TOKEN_ONLY = frozenset({("POST", "/hooks/sazito")})
WEBHOOK_HEADER = "webhook-token"
WITH_ONE_TIME_PASSWORD = frozenset({("GET", "/auth/me"), ("POST", "/auth/logout"), ("POST", "/auth/password")})
OWN_ACCOUNT = WITH_ONE_TIME_PASSWORD | {("PATCH", "/auth/me")}


def needed_permission(method: str, path: str) -> str:
    if path == "/users" or path.startswith("/users/"):
        return users.MANAGE_USERS
    return users.READ if method in SAFE_METHODS else users.WRITE


def _session(token: str | None) -> tuple[dict | None, bool]:
    """(the logged-in user or None, True when no user exists at all)."""
    conn = get_connection(db_path())
    try:
        user = session_user(conn, token) if token else None
        return user, user is None and not users.any_users(conn)
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):  # not migrated: the lifespan did not run; nobody can be logged in
            return None, True
        raise
    finally:
        conn.close()


async def authorize(request: Request) -> dict | None:
    """The user this request may go on as (None for OPEN), or an AppError."""
    method, path, headers = request.method, route_path(request.scope), request.headers
    if (method, path) == HEALTH:
        return None
    if not host_allowed(headers):
        raise NotAllowedError("The app is not served at this address", code=ErrorCode.HOST_NOT_ALLOWED)
    if (method, path) in TOKEN_ONLY:
        if not webhook_token_ok(headers.get(WEBHOOK_HEADER)):
            raise LoginError("The token is missing or wrong", code=ErrorCode.AUTH_REQUIRED, details={"no_users": False})
        return None
    writes = method not in SAFE_METHODS
    if writes and not origin_allowed(headers):
        raise NotAllowedError("A write must come from the app's own screens", code=ErrorCode.CSRF_FAILED)
    if (method, path) in OPEN:
        return None
    token = request.cookies.get(cookie_name(request))
    user, no_users = await run_in_threadpool(_session, token)
    if user is None:
        raise LoginError("Log in first", code=ErrorCode.AUTH_REQUIRED, details={"no_users": no_users})
    if writes and headers.get(CSRF_HEADER) != csrf_token(token):
        raise NotAllowedError("The CSRF header is missing or wrong", code=ErrorCode.CSRF_FAILED)
    if user["must_change_password"] and (method, path) not in WITH_ONE_TIME_PASSWORD:
        raise NotAllowedError("Choose a new password first", code=ErrorCode.PASSWORD_CHANGE_REQUIRED)
    if (method, path) not in OWN_ACCOUNT and not users.may(user["role"], needed_permission(method, path)):
        raise NotAllowedError(
            "This role may not do this", code=ErrorCode.ROLE_NOT_ALLOWED, details={"role": user["role"]}
        )
    if writes and (method, path) not in OWN_ACCOUNT and headers.get(SCREENS_HEADER) != SCREENS_VERSION:
        raise ConflictError(SCREENS_OUTDATED_MESSAGE, code=ErrorCode.SCREENS_OUTDATED)
    return user


class RequireLogin:
    """`authorize` in front of every request; `refuse` turns its AppError into the usual envelope. Answers are never cached:
    the next person at this computer must not find them."""

    def __init__(self, app: ASGIApp, refuse: Callable[[AppError, Request], Response]):
        self.app = app
        self.refuse = refuse

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":  # the app has no websockets; one added later must bring its own check
            await send({"type": "websocket.close", "code": 1008})
            return

        async def uncached(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).setdefault("Cache-Control", "no-store")
            await send(message)

        request = Request(scope, receive)
        try:
            user = await authorize(request)
        except AppError as exc:
            await self.refuse(exc, request)(scope, receive, uncached)
            return
        scope.setdefault("state", {})["user"] = user
        actor = current_actor.set(user["username"] if user else None)
        try:
            await self.app(scope, receive, uncached)
        finally:
            current_actor.reset(actor)
