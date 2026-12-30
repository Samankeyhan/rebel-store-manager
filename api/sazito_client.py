"""The only code of the app that talks to Sazito, and it can only read. The API key is a super-admin key (it could change prices and
stock), so sending anything but a GET is made impossible here, not just avoided: `_OnlyGet` refuses such a request before a connection
is opened, `_get` is the one place a request is made, and only for `PATHS`. tests/test_sazito_client.py holds this in place.

The settings (the shop's domain, the key, the webhook's secret token) come from one file that systemd hands to the service:
$CREDENTIALS_DIRECTORY/sazito.conf (the root-only /etc/rebel/sazito.conf of the server). There is no other way in: no option, no
variable, no file on a PC. Without that file nothing is read from Sazito and the webhook is closed. They are never logged or answered.

`GET /orders` answers a wrong key with 200 and an empty list, so an empty answer is believed only after `/orders/list`, which answers 401.
Sazito allows 60 requests a minute and at most 100 orders a page (its support, 2026-12-30). Every request of the app goes through `_get`,
which sends at most MOST_REQUESTS in any PER_SECONDS and waits before the next one: the regular read, the nightly one, the webhook's and
«دریافت الآن» together. It is a third of what is allowed, because a restarted app does not know what the one before it sent. Nothing is
tried twice in a row (api/sazito_pull.py waits longer after each failure)."""

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

CONF_NAME = "sazito.conf"
ORDERS, ORDERS_LIGHT = "/api/v1/orders", "/api/v1/orders/list"
PATHS = frozenset({ORDERS, ORDERS_LIGHT})
PAGE_SIZE = 50
MOST_REQUESTS, PER_SECONDS = 20, 60.0
PAUSE_SECONDS = 1.0
TIMEOUT_SECONDS = 30
MAX_PAGES = 200
MAX_BYTES = 20_000_000

KEY_REFUSED, RATE_LIMITED, UNREACHABLE, BAD_ANSWER = "KEY_REFUSED", "RATE_LIMITED", "UNREACHABLE", "BAD_ANSWER"


class SazitoError(Exception):
    """Why a read failed, as a code that is safe to log and to show: one of the four above, or HTTP_<status>."""

    def __init__(self, code: str, retry_after: int | None = None):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


class Stopped(Exception):
    """The app is stopping while a request waited for its turn; it was not sent."""


class ConfError(Exception):
    """The settings file cannot be used; the text names the line, never its value."""


@dataclass(frozen=True)
class Conf:
    base: str = field(repr=False)
    key: str = field(repr=False)
    webhook_token: str | None = field(default=None, repr=False)  # None until the webhook is made in Sazito's panel


def read_conf() -> Conf | None:
    """The settings systemd handed over; None when there are none (every PC, and a server that is not connected yet: there systemd hands
    over a file of only a comment, server/files/rebel.service)."""
    folder = os.environ.get("CREDENTIALS_DIRECTORY")
    path = Path(folder) / CONF_NAME if folder else None
    if path is None or not path.is_file():
        return None
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        raise ConfError("the file cannot be read") from None
    values = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    values = {name.strip(): value.strip() for name, value in values.items()}
    if not values:
        return None
    if not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", values.get("DOMAIN", "")):
        raise ConfError("DOMAIN")
    if not re.fullmatch(r"[\x21-\x7e]{8,}", values.get("API_KEY", "")):
        raise ConfError("API_KEY")
    token = values.get("WEBHOOK_TOKEN") or None
    if token is not None and not re.fullmatch(r"[\x21-\x7e]{16,}", token):
        raise ConfError("WEBHOOK_TOKEN")
    return Conf(f"https://{values['DOMAIN']}", values["API_KEY"], token)


class _OnlyGet(urllib.request.BaseHandler):
    """Runs before every connection: whatever built the request, only a GET without a body leaves this computer."""

    handler_order = 0

    def _check(self, request: urllib.request.Request) -> urllib.request.Request:
        if request.get_method() != "GET" or request.data is not None:
            raise PermissionError("Only GET may be sent to Sazito")
        return request

    http_request = https_request = _check


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The key is for one address; an answer that points elsewhere is an error."""

    def redirect_request(self, *args, **kwargs):
        return None


def _retry_after(error: urllib.error.HTTPError) -> int | None:
    text = (error.headers.get("Retry-After") or "").strip() if error.headers else ""
    return int(text) if text.isascii() and text.isdigit() and len(text) < 8 else None


class SazitoClient:
    def __init__(self, conf: Conf, wait: Callable[[float], object] = time.sleep, clock: Callable[[], float] = time.monotonic):
        """`wait(seconds)` runs when a request must wait for its turn; when it returns true (the app is stopping) that request is not sent."""
        self._conf = conf
        self._wait, self._clock = wait, clock
        self._sent: deque[float] = deque(maxlen=MOST_REQUESTS)
        self._turn = threading.Lock()
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _OnlyGet, _NoRedirect)

    def _take_turn(self) -> None:
        """Returns when one more request may be sent, and counts it."""
        with self._turn:
            if len(self._sent) == MOST_REQUESTS:
                wait = self._sent[0] + PER_SECONDS - self._clock()
                if wait > 0 and self._wait(wait):
                    raise Stopped
            self._sent.append(self._clock())

    def _get(self, path: str, params: dict) -> dict:
        """The `result` of one answer."""
        if path not in PATHS:
            raise PermissionError("Not an address the app reads")
        request = urllib.request.Request(
            f"{self._conf.base}{path}?{urllib.parse.urlencode(params)}",
            headers={"X-API-Key": self._conf.key, "Accept": "application/json", "User-Agent": "order-reader/1"},
            method="GET",
        )
        self._take_turn()
        try:
            with self._opener.open(request, timeout=TIMEOUT_SECONDS) as answer:
                body = answer.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as error:
            error.close()
            if error.code in (401, 403):
                raise SazitoError(KEY_REFUSED) from None
            if error.code == 429:
                raise SazitoError(RATE_LIMITED, _retry_after(error)) from None
            raise SazitoError(f"HTTP_{error.code}", _retry_after(error)) from None
        except PermissionError:
            raise
        except Exception:  # no connection, a time-out, a broken answer; the text could hold the address, so it is dropped
            raise SazitoError(UNREACHABLE) from None
        try:
            answer = json.loads(body) if len(body) <= MAX_BYTES else None
        except (ValueError, RecursionError):
            answer = None
        if not isinstance(answer, dict) or answer.get("error") or not isinstance(answer.get("result"), dict):
            raise SazitoError(BAD_ANSWER)
        return answer["result"]

    def check_key(self) -> None:
        """KEY_REFUSED when the key is wrong: this address says so, unlike the full list."""
        self._get(ORDERS_LIGHT, {"page_number": 1, "page_size": 1})

    def order_pages(self, filters: dict[str, str], pause: Callable[[float], object], oldest: str | None = None) -> Iterator[list]:
        """The full orders that match, newest first, a page at a time. `pause(seconds)` runs between two pages; when it returns true
        (the app is stopping) the reading ends. `oldest` (ISO, UTC): stop after a page that reaches an older order, should Sazito not
        apply the date filter."""
        wanted = json.dumps([{"name": name, "value": value} for name, value in filters.items()], separators=(",", ":"))
        seen = 0
        for number in range(1, MAX_PAGES + 1):
            result = self._get(ORDERS, {"page_number": number, "page_size": PAGE_SIZE, "filters": wanted})
            orders, total = result.get("orders"), result.get("total_count")
            if orders is None and total == 0:
                orders = []
            if not isinstance(orders, list):
                raise SazitoError(BAD_ANSWER)
            seen += len(orders)
            total = total if type(total) is int else None
            if not orders:
                if number == 1 or (total or 0) == 0:
                    self.check_key()
                return
            yield orders
            if total is not None and seen >= total:
                return
            last = orders[-1].get("created_at") if isinstance(orders[-1], dict) else None
            if oldest is not None and isinstance(last, str) and last < oldest:
                return
            if pause(PAUSE_SECONDS):
                return
        raise SazitoError(BAD_ANSWER)  # it never ends: not the answer of a shop this size
