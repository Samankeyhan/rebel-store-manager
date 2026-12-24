"""The integrity check (tools/integrity_check) run once, shortly after the app starts. It runs in a background thread on a
temporary snapshot of the database, so data entered meanwhile cannot look like a mismatch, and keeps only the result in
memory for `GET /integrity-status`: check keys, never a row, a name or an amount. It writes nothing to the database."""

import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from db.backup import absolute_db_path, snapshot_database
from db.timeutil import now_utc
from tools.integrity_check.checks import run_checks
from tools.integrity_check.readonly import open_readonly, schema_version

log = logging.getLogger("rebel.integrity")

START_DELAY_SECONDS = 5.0  # let the first screen load first
SNAPSHOT_SUFFIX = ".integrity-tmp.db"  # ends in .db, so git ignores a leftover in data/


@dataclass(frozen=True)
class IntegrityStatus:
    state: str  # "pending" | "ok" (warnings included) | "failed" | "incomplete"
    problem_checks: tuple[str, ...] = ()  # keys of the checks that found a problem
    unfinished_checks: tuple[str, ...] = ()  # keys of the checks that could not run
    checked_at: str | None = None  # UTC


_status = IntegrityStatus("pending")


def current_status() -> IntegrityStatus:
    return _status


def start_delay() -> float:
    """Seconds between startup and the check ($REBEL_INTEGRITY_DELAY_SECONDS overrides it, for tests)."""
    try:
        return float(os.environ.get("REBEL_INTEGRITY_DELAY_SECONDS", START_DELAY_SECONDS))
    except ValueError:
        return START_DELAY_SECONDS


def snapshot_path(db_path: str) -> Path:
    path = absolute_db_path(db_path)
    return path.with_name(path.name + SNAPSHOT_SUFFIX)


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("the check's snapshot could not be removed (%s)", type(exc).__name__)


def check_snapshot(db_path: str) -> IntegrityStatus:
    """Snapshot the database, run every check on the copy, remove the copy. Raises when the check cannot run at all."""
    copy = snapshot_path(db_path)
    try:
        _remove(copy)  # left behind if the app was killed during an earlier check
        snapshot_database(db_path, copy)
        conn = open_readonly(copy)
        try:
            number, _ = schema_version(conn)
            results = run_checks(conn, number)
        finally:
            conn.close()
    finally:
        _remove(copy)
    problems = tuple(r.key for r in results if r.fails)
    unfinished = tuple(r.key for r in results if r.error is not None)
    state = "failed" if problems else "incomplete" if unfinished else "ok"
    return IntegrityStatus(state, problems, unfinished, now_utc())


class StartupCheck(threading.Thread):
    """Waits `delay` seconds, runs the check once and stores the result. A daemon thread whose work is wrapped: it cannot
    block the start or crash the app."""

    def __init__(self, db_path: str, delay: float):
        global _status
        super().__init__(name="integrity-check", daemon=True)
        self._path = db_path
        self._delay = delay
        self._stop_event = threading.Event()
        _status = IntegrityStatus("pending")

    def run(self) -> None:
        global _status
        if self._stop_event.wait(self._delay):
            return
        started = time.monotonic()
        try:
            status = check_snapshot(self._path)
        except BaseException as exc:  # never the message: it can hold a name or an amount
            log.error("integrity check could not run: %s", type(exc).__name__)
            status = IntegrityStatus("incomplete", checked_at=now_utc())
        _status = status
        log.info("integrity check: %s in %.1f s; problems: %s; unfinished: %s", status.state, time.monotonic() - started,
                 ",".join(status.problem_checks) or "none", ",".join(status.unfinished_checks) or "none")

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=30)
