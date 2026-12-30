"""When the app reads Sazito (accounting-rules section 29): one thread in the app's one process, like the backup checker.
- Every 10 minutes the orders of the last 3 days; once a night (after 03:00 in the shop's time, or at the next start) those of the last
  45 days, because Sazito tells nobody when the items of an order are edited, and has no "changed since" filter.
- The webhook (`announce`) names an order: it is read at once by its id. What the webhook's body says is never used.
- «دریافت الآن» (`ask`) reads the last 3 days at once.
All of it runs in this one thread through one client, which keeps the number of requests a minute (api/sazito_client.py).
Nothing is asked of Sazito before the start moment (`sazito_link.import_from`) is set and has come, nor for orders before it.
After a failure the thread waits 10, 20, 40, then 60 minutes; after a 429 also at least what Sazito asks for, «دریافت الآن» included.
It only reads and fills the inbox (`db.sazito_orders.receive_orders`); a sale is only ever made by a manager.
For the server's watcher (server/files/rebel-watch) `$RUNTIME_DIRECTORY/sazito.json` says after every turn how it goes.
The log, that file and `sazito_link.last_error` hold codes and counts, never a name, an amount, the address or the key."""

import hmac
import json
import logging
import os
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from api.sazito_client import RATE_LIMITED, Conf, ConfError, SazitoClient, SazitoError, Stopped, read_conf
from db.audit import AUTO_ACTOR_PREFIX, current_actor
from db.connection import get_connection
from db.errors import ConflictError, ErrorCode
from db.sazito_mapping import get_link, note_read, note_webhook
from db.sazito_orders import count_unheard, receive_orders
from db.timeutil import local_minute, now_utc

log = logging.getLogger("rebel.sazito")

EVERY_SECONDS = 600
RECENT_DAYS, NIGHTLY_DAYS = 3, 45
NIGHT_HOUR = "03"
FIRST_SECONDS = 20  # after the start: the first screens load first
GATHER_SECONDS = 2  # Sazito sends two events for one change
LONGEST_WAIT = 3600
LONGEST_ASKED = 6 * 3600  # however long Sazito asks for
AGAIN_SECONDS = 30  # between two «دریافت الآن»
IDS_AT_ONCE = 50  # one page
MOST_ANNOUNCED = 200

UNHEARD_MINUTES = 30  # Sazito sends an event again for 5 minutes; an order it still did not name by then was not told
BAD_SETTINGS = "BAD_SETTINGS"

NOT_SET_UP, NO_START = "not_set_up", "no_start"


def _iso(moment: str) -> str:
    """A stored UTC moment as Sazito wants it."""
    return moment.replace(" ", "T") + "Z"


def _seconds(moment: str | None) -> float | None:
    return None if moment is None else datetime.fromisoformat(moment).replace(tzinfo=UTC).timestamp()


def _tell_watcher(**facts) -> None:
    """In one move, and readable for everybody on the server: it holds times, codes and a count. Nowhere but on the server."""
    folder = os.environ.get("RUNTIME_DIRECTORY")
    if not folder:
        return
    try:
        temp = Path(folder) / "sazito.json.new"
        temp.write_text(json.dumps(facts), encoding="utf-8")
        temp.chmod(0o644)
        os.replace(temp, Path(folder) / "sazito.json")
    except OSError as exc:  # the file grows old, and the watcher judges by the times in it
        log.error("sazito: the watcher could not be told (%s)", type(exc).__name__)


class SazitoPuller(threading.Thread):
    def __init__(self, db_path: str, conf: Conf, client: SazitoClient | None = None, clock=time.monotonic):
        super().__init__(name="sazito-pull", daemon=True)
        self._path = db_path
        self._token = conf.webhook_token
        self._clock = clock
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop_event = threading.Event()
        self._client = client or SazitoClient(conf, wait=self._stop_event.wait)
        self._announced: set[int] = set()
        self._webhook_came = self._asked = False
        self._asked_at: float | None = None
        self._next = clock() + FIRST_SECONDS
        self._quiet_until = self._blocked_until = clock()
        self._failures = 0
        self._night_done: str | None = None
        self._unreadable: set[int] = set()
        self.running = False
        self._alive_since = now_utc()
        self._reading_since: str | None = None  # when this process first had a start moment that has come

    # ---------------------------------------------------------------- called by the API

    def webhook_token_ok(self, given: str | None) -> bool:
        return self._token is not None and given is not None and hmac.compare_digest(given.encode(), self._token.encode())

    def announce(self, sazito_id: int | None) -> None:
        """The webhook came; None when it named no order (the regular read finds it)."""
        with self._lock:
            self._webhook_came = True
            if sazito_id is not None and len(self._announced) < MOST_ANNOUNCED:
                self._announced.add(sazito_id)
        self._wake.set()

    def ask(self) -> None:
        """«دریافت الآن». SAZITO_PULL_TOO_SOON right after another one, and for as long as Sazito asked to be left alone."""
        with self._lock:
            now = self._clock()
            if self.running or self._asked:
                return  # it is already being done
            wait = max(self._blocked_until, (self._asked_at + AGAIN_SECONDS) if self._asked_at is not None else now) - now
            if wait > 0:
                raise ConflictError(
                    "Sazito was read a moment ago, or asked to wait", code=ErrorCode.SAZITO_PULL_TOO_SOON,
                    details={"retry_after_seconds": int(wait) + 1},
                )
            self._asked, self._asked_at = True, now
        self._wake.set()

    def state(self) -> dict:
        with self._lock:
            return {
                "running": int(self.running or self._asked), "next_read_in_seconds": max(0, int(self._next - self._clock())),
                "webhook_ready": int(self._token is not None), "unreadable_orders": sorted(self._unreadable),
            }

    # ---------------------------------------------------------------- the thread

    def run(self) -> None:
        current_actor.set(AUTO_ACTOR_PREFIX + "sazito")
        self._report()
        while not self._stop_event.is_set():
            self._wake.wait(max(0.0, self._next - self._clock()))
            self._wake.clear()
            if self._announced and self._stop_event.wait(GATHER_SECONDS):
                return
            if not self._stop_event.is_set():
                self.turn()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake.set()
        self.join(timeout=10)

    def turn(self) -> None:
        """Do whatever is due now. Never raises."""
        with self._lock:
            asked, webhook, self._asked, self._webhook_came = self._asked, self._webhook_came, False, False
            now = self._clock()
            quiet = now < self._blocked_until or (now < self._quiet_until and not asked)
            self.running = not quiet
        try:
            conn = get_connection(self._path)
            try:
                if webhook:
                    note_webhook(conn)
                if not quiet:
                    self._read(conn, asked or now >= self._next)
            finally:
                conn.close()
        except Exception as exc:  # the database is busy or full: nothing was half written, and it is tried again
            log.error("sazito: a read could not be stored (%s)", type(exc).__name__)
            self._wait_longer(None)
        finally:
            with self._lock:
                self.running = False
        self._report()

    def _report(self) -> None:
        """For the watcher. `unheard`: paid orders the reads found and the webhook never named, placed since its last call (or since
        this start); a webhook that works leaves none."""
        if not os.environ.get("RUNTIME_DIRECTORY"):
            return
        try:
            conn = get_connection(self._path)
            try:
                link = get_link(conn)
                long_ago = (datetime.now(UTC) - timedelta(minutes=UNHEARD_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
                unheard = count_unheard(conn, max(self._alive_since, link["last_webhook_at"] or ""), long_ago) if self._token else 0
            finally:
                conn.close()
            _tell_watcher(
                reading_since=_seconds(self._reading_since), last_read=_seconds(link["last_read_at"]), error=link["last_error"],
                webhook_ready=self._token is not None, last_webhook=_seconds(link["last_webhook_at"]), unheard=unheard,
            )
        except Exception as exc:
            log.error("sazito: the watcher could not be told (%s)", type(exc).__name__)

    def _read(self, conn, regular: bool) -> None:
        start = get_link(conn)["import_from"]
        now = now_utc()
        if start is None or start > now:  # nothing is taken yet
            with self._lock:
                self._announced.clear()
            self._next = self._clock() + EVERY_SECONDS
            return
        self._reading_since = self._reading_since or now
        today, hour = local_minute(now, conn).split(" ")
        nightly = self._night_done != today and (hour >= NIGHT_HOUR or self._night_done is None)
        with self._lock:  # taken out first: one that is named again while it is read is read again
            ids, self._announced = sorted(self._announced), set()
        left = set(ids)
        try:
            try:
                for at in range(0, len(ids), IDS_AT_ONCE):
                    some = ids[at:at + IDS_AT_ONCE]
                    self._take(conn, "webhook", {"ids": ",".join(map(str, some))}, announced=True)
                    left.difference_update(some)
            finally:
                with self._lock:
                    self._announced |= left
            if regular:
                days = NIGHTLY_DAYS if nightly else RECENT_DAYS
                since = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
                since = _iso(max(since, start))
                self._take(conn, "nightly" if nightly else "recent", {"start_date": since}, oldest=since)
        except Stopped:
            return
        except SazitoError as error:
            log.warning("sazito: read failed code=%s", error.code)
            self._wait_longer(error)  # first: what Sazito asks for holds even if the note cannot be written
            note_read(conn, error.code)
            return
        if self._stop_event.is_set():
            return
        self._failures = 0
        if ids or regular:
            note_read(conn)
        if regular:
            if nightly:
                self._night_done = today
            self._next = self._clock() + EVERY_SECONDS

    def _take(self, conn, kind: str, filters: dict, oldest: str | None = None, announced: bool = False) -> None:
        total = {"new": 0, "changed": 0, "unchanged": 0, "skipped": 0}
        for orders in self._client.order_pages(filters, self._stop_event.wait, oldest):
            counts = receive_orders(conn, orders, announced=announced)
            total = {name: total[name] + counts[name] for name in total}
            broken = {number for number in counts["unreadable"] if number is not None}
            with self._lock:
                self._unreadable -= {order.get("id") for order in orders if isinstance(order, dict) and type(order.get("id")) is int}
                self._unreadable |= broken
            if announced:
                break  # the ids asked for fit on one page; more would mean that Sazito did not apply the filter
        log.info("sazito: read kind=%s %s unreadable=%d", kind, " ".join(f"{k}={v}" for k, v in total.items()), len(self._unreadable))

    def _wait_longer(self, error: SazitoError | None) -> None:
        now = self._clock()
        wait = min(EVERY_SECONDS * 2 ** min(self._failures, 5), LONGEST_WAIT)
        self._failures += 1
        asked_for = min(error.retry_after or 0, LONGEST_ASKED) if error else 0
        with self._lock:
            if error and (error.code == RATE_LIMITED or asked_for):
                self._blocked_until = now + max(asked_for, 60)
            self._quiet_until = self._next = max(now + wait, self._blocked_until)


# ---------------------------------------------------------------- the one of the running app

_puller: SazitoPuller | None = None


def start_puller(db_path: str) -> None:
    """At the start of the app. Settings that cannot be used are logged by name, and the app runs without Sazito."""
    global _puller
    try:
        conf = read_conf()
    except ConfError as error:
        log.error("sazito: the settings cannot be used: %s", error)
        _tell_watcher(error=BAD_SETTINGS)
        return
    if conf is not None:
        _puller = SazitoPuller(db_path, conf)
        _puller.start()
        log.info("sazito: connected; webhook %s", "ready" if conf.webhook_token else "not set up")


def stop_puller() -> None:
    global _puller
    if _puller is not None:
        _puller.stop()
        _puller = None


def webhook_token_ok(given: str | None) -> bool:
    """False for everyone while no token is set up."""
    return _puller is not None and _puller.webhook_token_ok(given)


def announce(sazito_id: int | None) -> None:
    if _puller is not None:
        _puller.announce(sazito_id)


def ask(import_from: str | None) -> None:
    reason = NOT_SET_UP if _puller is None else NO_START if import_from is None or import_from > now_utc() else None
    if reason is not None:
        raise ConflictError("Sazito is not read yet", code=ErrorCode.SAZITO_NOT_CONNECTED, details={"reason": reason})
    _puller.ask()


def state() -> dict:
    """What the screen shows beside the stored moments of `sazito_link`."""
    if _puller is None:
        return {"is_set_up": 0, "running": 0, "next_read_in_seconds": None, "webhook_ready": 0, "unreadable_orders": []}
    return {"is_set_up": 1, **_puller.state()}
