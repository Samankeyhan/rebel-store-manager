"""The integrity check made after the app starts (api/integrity.py): what it reports for a clean database, a warning, a
problem and a crash; it never delays the start; its snapshot is removed. Fictional data on temp databases."""

import sqlite3
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import integrity
from api.main import app
from db.backup import snapshot_database
from db.connection import init_db
from tools.integrity_check.checks import CHECKS
from tools.integrity_check.report import CheckResult, Row

FRONTEND_COPY = Path(__file__).resolve().parent.parent / "frontend" / "components" / "dashboard" / "copy.ts"


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "shop.db"
    init_db(str(path))
    return path


def _fake(monkeypatch, *results):
    monkeypatch.setattr(integrity, "run_checks", lambda conn, number: list(results))


def _result(key, fails=0, warns=0, error=None):
    result = CheckResult(key, f"check {key}", error=error)
    result.fails = [Row("t", 1, "f", 1, 2)] * fails
    result.warns = [Row("t", 1, "f", 1, 2)] * warns
    return result


def _leftovers(db):
    return sorted(p.name for p in db.parent.iterdir() if "integrity-tmp" in p.name)


def test_a_clean_database_is_ok_and_the_snapshot_is_removed(db):
    before = db.read_bytes()
    status = integrity.check_snapshot(str(db))
    assert (status.state, status.problem_checks, status.unfinished_checks) == ("ok", (), ())
    assert status.checked_at
    assert _leftovers(db) == []
    assert db.read_bytes() == before


def test_a_real_problem_is_found_by_its_key(db):
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("INSERT INTO product_recipe (product_id, material_id, quantity_needed) VALUES (999, 999, 1)")
    conn.commit()
    conn.close()
    status = integrity.check_snapshot(str(db))
    assert status.state == "failed" and "a" in status.problem_checks
    assert _leftovers(db) == []


def test_warnings_alone_are_ok(db, monkeypatch):
    _fake(monkeypatch, _result("a"), _result("c", warns=2))
    assert integrity.check_snapshot(str(db)).state == "ok"


def test_problems_and_unfinished_checks_are_listed_apart(db, monkeypatch):
    _fake(monkeypatch, _result("b", fails=2), _result("e", error="boom"), _result("f"))
    status = integrity.check_snapshot(str(db))
    assert (status.state, status.problem_checks, status.unfinished_checks) == ("failed", ("b",), ("e",))
    _fake(monkeypatch, _result("e", error="boom"))
    assert integrity.check_snapshot(str(db)).state == "incomplete"


def test_a_crash_reads_incomplete_removes_the_snapshot_and_logs_no_message(db, monkeypatch, caplog):
    def crash(conn, number):
        assert _leftovers(db)  # the snapshot exists while the checks run
        raise RuntimeError("secret customer name")

    monkeypatch.setattr(integrity, "run_checks", crash)
    thread = integrity.StartupCheck(str(db), 0)
    thread.start()
    thread.join(10)
    assert integrity.current_status().state == "incomplete"
    assert _leftovers(db) == []
    assert "secret customer name" not in caplog.text


def test_a_leftover_snapshot_from_a_killed_run_is_replaced_and_removed(db):
    integrity.snapshot_path(str(db)).write_bytes(b"not a database")
    assert integrity.check_snapshot(str(db)).state == "ok"
    assert _leftovers(db) == []


def test_a_missing_database_is_not_created_and_reads_incomplete(tmp_path):
    missing = tmp_path / "none.db"
    thread = integrity.StartupCheck(str(missing), 0)
    thread.start()
    thread.join(10)
    assert integrity.current_status().state == "incomplete"
    assert not missing.exists() and _leftovers(missing) == []


def test_the_snapshot_is_a_copy_that_later_writes_do_not_change(db, tmp_path):
    copy = tmp_path / "copy.db"
    snapshot_database(db, copy)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE later (x)")
    conn.commit()
    conn.close()
    taken = sqlite3.connect(copy)
    assert taken.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'later'").fetchone()[0] == 0
    assert taken.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] > 0
    taken.close()


def test_the_app_answers_while_the_check_is_still_running(monkeypatch):
    release, running = threading.Event(), threading.Event()

    def slow(conn, number):
        running.set()
        release.wait(20)
        return [_result("a")]

    monkeypatch.setenv("REBEL_INTEGRITY_DELAY_SECONDS", "0")
    monkeypatch.setattr(integrity, "run_checks", slow)
    started = time.monotonic()
    with TestClient(app) as client:
        assert time.monotonic() - started < 10
        assert running.wait(10)
        assert client.get("/integrity-status").json()["state"] == "pending"
        assert client.get("/products").status_code == 200
        release.set()
        for _ in range(100):
            body = client.get("/integrity-status").json()
            if body["state"] != "pending":
                break
            time.sleep(0.05)
        assert (body["state"], body["problem_checks"], body["unfinished_checks"]) == ("ok", [], [])


def test_stopping_before_the_delay_ends_runs_nothing(monkeypatch):
    calls = []
    monkeypatch.setenv("REBEL_INTEGRITY_DELAY_SECONDS", "60")
    monkeypatch.setattr(integrity, "run_checks", lambda conn, number: calls.append(1) or [])
    started = time.monotonic()
    with TestClient(app) as client:
        assert client.get("/integrity-status").json()["state"] == "pending"
    assert time.monotonic() - started < 30 and calls == []


def test_every_check_has_a_persian_name_on_the_dashboard():
    copy = FRONTEND_COPY.read_text(encoding="utf-8")
    block = copy[copy.index("integrityChecks"):]
    block = block[: block.index("}")]
    for check in CHECKS:
        assert f"\n    {check.key}: " in block, check.key
