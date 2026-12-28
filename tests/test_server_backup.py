"""tools/server/backup.py and restore.py on real databases in temporary folders; only systemd and the two child processes are scripted."""

import hashlib
import io
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from db.connection import PROJECT_ROOT, init_db
from tools.server import backup, restore, update

OK = (0, "OK\n")


class Server(update.ServerCtx):
    def __init__(self, home: Path):
        super().__init__(root=home / "app", env={}, out=lambda text: self.lines.append(text), sleep=lambda s: None)
        self.sync = lambda: None
        self.lines: list[str] = []
        self.active, self.bad_starts, self.stops = True, 0, 0
        self.integrity_result = OK

    text = property(lambda self: "\n".join(self.lines))

    def integrity(self, path=None):
        return self.integrity_result

    def migrate(self, path=None):
        init_db(path)
        return OK

    def stop_app(self):
        self.active, self.stops = False, self.stops + 1
        return 0

    def start_app(self):
        assert self.db.exists()  # the app would make an empty one
        self.active = self.bad_starts <= 0
        self.bad_starts -= 1
        return 0 if self.active else 1


def make(path: Path, *names: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    init_db(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.executemany("INSERT INTO partners (name, current_percentage) VALUES (?, 1)", [(name,) for name in names])
        conn.commit()
    return path


def names(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as conn:
        return [row[0] for row in conn.execute("SELECT name FROM partners ORDER BY id")]


@pytest.fixture
def server(tmp_path):
    ctx = Server(tmp_path)
    shutil.copytree(PROJECT_ROOT / "migrations", ctx.root / "migrations")
    make(ctx.db, "now")
    (ctx.root / "data" / "logs").mkdir()
    return ctx


@pytest.fixture
def old(tmp_path):
    return make(tmp_path / "old.db", "then")


def check(server, path: Path, *options: str) -> int:
    return restore.main(["--check", *options], server, io.BytesIO(path.read_bytes()))


def kept(server) -> list[Path]:
    return sorted((server.db.parent / restore.KEPT).glob("*.db"))


# ------------------------------------------------------------------ backup


def test_a_backup_has_a_checksum_and_a_status(server, tmp_path):
    out = tmp_path / "out"
    assert backup.main(["--db", str(server.db), "--folder", str(out)], server) == 0
    status = json.loads((out / "status.json").read_text(encoding="utf-8"))
    made = out / status["name"]
    assert (status["ok"], status["check"], status["kept"]) == (True, 0, 1)
    assert names(made) == ["now"]
    line = (out / f"{made.name}.sha256").read_text(encoding="utf-8")
    assert line == f"{hashlib.sha256(made.read_bytes()).hexdigest()}  {made.name}\n"  # what sha256sum -c reads


def test_a_checksum_goes_with_its_backup(server, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    for day in range(1, 6):
        shutil.copy(server.db, out / f"daily-2026-01-0{day}-120000.db")
        (out / f"daily-2026-01-0{day}-120000.db.sha256").write_text("x")
    backup.back_up(server, server.db, out, keep=3)
    left = {path.name for path in out.glob("daily-*.db")}
    assert len(left) == 3 and {path.name.removesuffix(".sha256") for path in out.glob("*.sha256")} == left


def test_problems_in_the_data_are_told_and_the_backup_stays(server, tmp_path):
    server.integrity_result = (1, "FAIL")
    assert backup.main(["--db", str(server.db), "--folder", str(tmp_path / "out")], server) == 1
    assert json.loads((tmp_path / "out" / "status.json").read_text(encoding="utf-8"))["check"] == 1
    assert len(list((tmp_path / "out").glob("daily-*.db"))) == 1


def test_a_failed_backup_is_written_down_and_deletes_nothing(server, tmp_path):
    out = tmp_path / "out"
    assert backup.main(["--db", str(server.db), "--folder", str(out)], server) == 0
    server.db.write_bytes(b"not a database" * 100)
    assert backup.main(["--db", str(server.db), "--folder", str(out)], server) == 2
    status = json.loads((out / "status.json").read_text(encoding="utf-8"))
    assert status["ok"] is False and set(status) == {"at", "ok", "reason"}
    assert len(list(out.glob("daily-*.db"))) == 1


def test_without_a_database_none_is_made(server, tmp_path):
    assert backup.main(["--db", str(tmp_path / "none.db"), "--folder", str(tmp_path / "out")], server) == 2
    assert not (tmp_path / "none.db").exists()


# ------------------------------------------------------------------ restore


def test_a_good_restore_keeps_the_database_that_was_in_use(server, old):
    assert check(server, old, "--sha256", hashlib.sha256(old.read_bytes()).hexdigest()) == 0
    assert names(server.db) == ["now"] and server.stops == 0  # so far only a copy was tried
    assert "This backup" in server.text and "In use now" in server.text
    assert restore.main(["--apply"], server) == 0
    assert names(server.db) == ["then"] and server.active
    assert [names(path) for path in kept(server)] == [["now"]]
    assert not (server.db.parent / restore.TRIAL).exists()


@pytest.mark.parametrize("damage, why", [
    (lambda data: b"", "healthy"),
    (lambda data: data[: len(data) // 2], "healthy"),
    (lambda data: data[:8000] + bytes(4096) + data[12096:], "healthy"),
    (lambda data: b"PK\x03\x04" + data[4:], "healthy"),
])
def test_a_damaged_file_is_refused(server, old, tmp_path, damage, why):
    bad = tmp_path / "bad.db"
    bad.write_bytes(damage(old.read_bytes()))
    assert check(server, bad) == 1
    assert why in server.text and "Nothing was changed" in server.text
    assert names(server.db) == ["now"] and server.stops == 0 and not (server.db.parent / restore.TRIAL).exists()


@pytest.mark.parametrize("now, backup, orders, warns", [
    ("12:30", "12:29", 1, True), ("12:29", "12:30", 1, False), (None, "12:30", 1, False), ("12:30", "12:29", 0, False)])  # 0: only the trial user
def test_it_says_when_the_data_in_use_is_newer_than_the_backup(server, old, now, backup, orders, warns, monkeypatch):
    real = restore.facts

    def facts(path):
        time = now if path == server.db else backup
        return {**real(path), "Orders": orders, "Last change": f"2026-12-28 {time}" if time else "-"}

    monkeypatch.setattr(restore, "facts", facts)
    assert check(server, old) == 0 and ("changed AFTER this backup" in server.text) == warns


def test_a_wrong_checksum_is_refused(server, old):
    assert check(server, old, "--sha256", "0" * 64) == 1
    assert "checksum" in server.text


def test_another_database_is_refused(server, tmp_path):
    other = tmp_path / "other.db"
    with closing(sqlite3.connect(other)) as conn:
        conn.execute("CREATE TABLE orders (id)")
        conn.commit()
    assert check(server, other) == 1 and "database of this app" in server.text


def test_a_backup_of_a_newer_version_is_refused(server, old):
    with closing(sqlite3.connect(old)) as conn:
        conn.execute("INSERT INTO schema_migrations (filename, content_hash) VALUES ('999_later.sql', 'x')")
        conn.commit()
    assert check(server, old) == 1 and "999_later.sql" in server.text and "Update the server first" in server.text


def test_problems_in_the_data_need_an_extra_word(server, old):
    server.integrity_result = (1, "stock: FAIL")
    assert check(server, old) == 1 and "--accept-problems" in server.text
    assert check(server, old, "--accept-problems") == 0


def test_a_broken_database_in_use_can_be_replaced(server, old):
    server.db.write_bytes(b"broken" * 1000)
    Path(f"{server.db}-journal").write_bytes(b"left over")
    assert check(server, old) == 0 and "cannot be read" in server.text
    assert restore.main(["--apply"], server) == 0
    assert names(server.db) == ["then"] and not Path(f"{server.db}-journal").exists()  # it would have been played into the new one
    assert kept(server)[0].read_bytes().startswith(b"broken")


def test_a_missing_database_can_be_restored(server, old):
    server.db.unlink()
    assert check(server, old) == 0 and restore.main(["--apply"], server) == 0
    assert names(server.db) == ["then"] and not kept(server)


def test_when_the_app_does_not_start_the_earlier_database_comes_back(server, old):
    assert check(server, old) == 0
    server.bad_starts = 1
    assert restore.main(["--apply"], server) == 1
    assert names(server.db) == ["now"] and server.active and "NOT RESTORED" in server.text


def test_when_it_starts_with_neither_it_says_so(server, old):
    assert check(server, old) == 0
    server.bad_starts = 2
    assert restore.main(["--apply"], server) == 2 and "DOES NOT RUN" in server.text


def test_nothing_is_applied_without_a_check_or_after_a_change(server, old):
    assert restore.main(["--apply"], server) == 1 and server.stops == 0
    assert check(server, old) == 0
    with open(server.db.parent / restore.TRIAL / "shop.db", "ab") as handle:
        handle.write(b"x")
    assert restore.main(["--apply"], server) == 1 and names(server.db) == ["now"] and server.stops == 0


def test_not_during_an_unfinished_update(server, old):
    (server.root / "data" / "logs" / "update-state.json").write_text('{"step": 7, "restarted": false}', encoding="utf-8")
    assert check(server, old) == 0
    assert restore.main(["--apply"], server) == 1 and names(server.db) == ["now"] and server.stops == 0
