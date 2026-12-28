"""tools/old_laptop/close-old-laptop.cmd, the real file under Windows PowerShell, on a played shop laptop in a temporary folder: its two Python
commands are stand-ins that say what release e181e6c says. The whole way with that release was walked by hand (docs/RUNNING-server.md)."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from db.connection import PROJECT_ROOT
from tools.server import domain
from tools.server.move import SHOP_BACKUP

HELPER = PROJECT_ROOT / "tools" / "old_laptop" / "close-old-laptop.cmd"
RAW = HELPER.read_bytes()
SCRIPT = RAW.decode("utf-8")
START_FILES = ("start-rebel.cmd", "update-rebel.cmd")
PANEL = "https://kiosk.example.test"  # not the real one: the address of the setting must reach what the shop staff see
windows = pytest.mark.skipif(sys.platform != "win32", reason="runs a Windows .cmd file")

RUN_APP = '''
import os, shutil, sys, time
from pathlib import Path
trouble, data = os.environ.get("TROUBLE"), Path("data")
running = data / "running"
with open(data / "calls.txt", "a") as calls:
    calls.write(" ".join(sys.argv[1:]) + ("+REBEL_DB" if "REBEL_DB" in os.environ else "") + "\\n")
if "--stop" not in sys.argv:
    if trouble == "start":
        sys.exit("The screens could not be built")
    running.touch()
    sys.exit(0)
if not running.exists():
    print("Rebel Store Manager is not running (no pid file).")
    sys.exit(1)
if trouble == "stop":
    sys.exit(2)
running.unlink()
name = time.strftime("daily-%Y-%m-%d-%H%M%S.db")
if trouble == "no backup":
    print("WARNING: no backup was made before stopping (timed out). Stopping anyway.")
else:
    (data / "backups").mkdir(exist_ok=True)
    made = Path(shutil.copyfile(data / "shop.db", data / "backups" / name))
    if trouble == "old":
        os.utime(made, (time.time() - 3600,) * 2)
    print(f"Backup before stopping: {name} saved.")
print("Stopped.")
'''
INTEGRITY = '''
import os, sys
assert sys.argv[1] == "--db" and os.path.isfile(sys.argv[2])
sys.exit(1 if os.environ.get("TROUBLE") == "integrity" else 0)
'''


class ShopLaptop:
    def __init__(self, base: Path):
        self.root, self.desktop, self.data = base / "rebel store (old)", base / "Desktop فروشگاه", base / "rebel store (old)" / "data"
        for name, code in (("run_app", RUN_APP), ("integrity_check", INTEGRITY)):
            (self.root / "tools" / name).mkdir(parents=True)
            (self.root / "tools" / name / "__main__.py").write_text(code, encoding="utf-8")
        (self.root / ".venv" / "Scripts").mkdir(parents=True)
        shutil.copy(sys.executable, self.root / ".venv" / "Scripts" / "python.exe")
        shutil.copy(Path(sys.prefix) / "pyvenv.cfg", self.root / ".venv")
        self.data.mkdir()
        self.desktop.mkdir()
        with closing(sqlite3.connect(self.data / "shop.db")) as conn:
            conn.execute("CREATE TABLE orders (id INTEGER)")
            conn.commit()
        for name in START_FILES:
            (self.root / name).write_bytes(f"@echo the original {name}\r\n".encode())
        self.helper = base / "from Bale" / HELPER.name
        self.helper.parent.mkdir()
        text = HELPER.read_bytes().decode("utf-8")
        self.helper.write_bytes(domain.stamp(text, domain.STAMPED["tools/old_laptop/close-old-laptop.cmd"], PANEL.removeprefix("https://")).encode("utf-8"))
        self.before = self.state()

    def state(self) -> dict:
        """Everything a person could miss afterwards."""
        return {name: (self.root / name).read_bytes() for name in (*START_FILES, "data/shop.db")}

    def run(self, *options: str, trouble: str = "", yes: bool = True) -> int:
        command = [str(self.helper), "--console", "--folder", str(self.root), "--desktop", str(self.desktop), *(["--yes"] if yes else []), *options]
        env = {**os.environ, "TROUBLE": trouble, "REBEL_DB": "a practice copy that must not be used"}
        done = subprocess.run(command, env=env, input=b"", capture_output=True, timeout=120)
        self.text = done.stdout.decode("utf-8", "replace") + done.stderr.decode("utf-8", "replace")
        return done.returncode

    def folders(self) -> list[Path]:
        return sorted(self.desktop.iterdir())

    @property
    def calls(self) -> list[str]:
        path = self.data / "calls.txt"
        return path.read_text().split() if path.exists() else []

    @property
    def is_open(self) -> bool:
        return self.state() == self.before and not list(self.root.glob("*.before-move")) and not (self.data / "moved-to-server.json").exists()


@pytest.fixture
def shop(tmp_path):
    return ShopLaptop(tmp_path)


@windows
@pytest.mark.parametrize("app_runs", [False, True])
def test_it_makes_a_fresh_backup_and_closes_the_old_app(shop, app_runs):
    if app_runs:
        (shop.data / "running").touch()
    assert shop.run() == 0, shop.text
    assert shop.calls == ["--no-browser", "--stop"] and not (shop.data / "running").exists()
    (folder,) = shop.folders()
    assert re.fullmatch(r"rebel-move-\d{4}-\d{2}-\d{2}-\d{6}", folder.name) and folder.name in shop.text
    backup, beside = sorted(folder.iterdir())
    assert SHOP_BACKUP.fullmatch(backup.name) and backup.read_bytes() == (shop.data / "shop.db").read_bytes()
    assert beside.read_bytes() == f"{hashlib.sha256(backup.read_bytes()).hexdigest()}  {backup.name}\n".encode()  # what sha256sum -c reads
    assert (shop.data / "shop.db").read_bytes() == shop.before["data/shop.db"]
    assert json.loads((shop.data / "moved-to-server.json").read_text())["backup"] == backup.name
    for name in START_FILES:
        assert (shop.root / f"{name}.before-move").read_bytes() == shop.before[name]
        done = subprocess.run([str(shop.root / name)], env={**os.environ, "REBEL_NO_WINDOW": "1"}, input=b"", capture_output=True, timeout=60)
        said = done.stdout.decode("utf-8")
        assert done.returncode == 1 and "برنامهٔ این لپ‌تاپ بسته شده است" in said and PANEL in said and "the original" not in said


@windows
@pytest.mark.parametrize("trouble, says", [
    ("start", "برنامه باز نشد"), ("stop", "برنامه بسته نشد"), ("no backup", "پشتیبان تازه ساخته نشد"), ("old", "پشتیبان تازه ساخته نشد"),
    ("integrity", "یک مشکل پیدا کرد"), ("desktop", "روی دسکتاپ کپی نشد"), ("in use", "هنوز از اطلاعات فروشگاه استفاده می‌کند"),
])
def test_every_refusal_leaves_the_old_app_as_it_was(shop, trouble, says):
    (shop.data / "backups").mkdir()
    (shop.data / "backups" / "daily-2026-12-20-100000.db").write_bytes(b"an older backup")
    if trouble == "desktop":
        shop.desktop.rmdir()
        shop.desktop.write_text("not a folder")
    handle = open(shop.data / "shop.db", "rb") if trouble == "in use" else None
    try:
        assert shop.run(trouble=trouble) == 1, shop.text
    finally:
        if handle:
            handle.close()
    assert "انجام نشد" in shop.text and says in shop.text and "دست نخورده" in shop.text
    assert shop.is_open and (trouble == "desktop" or shop.folders() == [])


@windows
def test_without_a_yes_nothing_happens(shop):
    assert shop.run(yes=False) == 1 and "لغو شد" in shop.text and shop.is_open and shop.calls == [] and shop.folders() == []


@windows
def test_undo_puts_the_originals_back(shop):
    assert shop.run("--undo") == 0 and "بسته نشده است" in shop.text and shop.is_open
    assert shop.run() == 0 and not shop.is_open
    assert shop.run("--undo", yes=False) == 1 and not shop.is_open
    assert shop.run("--undo") == 0 and shop.is_open and len(shop.calls) == 2, shop.text
    assert shop.run() == 0 and not shop.is_open  # and closed again, another day


@windows
def test_a_second_double_click_does_not_make_a_second_backup(shop):
    assert shop.run() == 0
    closed = shop.state()
    assert shop.run(yes=False) == 1 and shop.state() == closed and len(shop.folders()) == 1 and len(shop.calls) == 2


@windows
def test_undo_without_an_original_changes_nothing(shop):
    assert shop.run() == 0
    (shop.root / "start-rebel.cmd.before-move").unlink()
    closed = shop.state()
    assert shop.run("--undo") == 1 and "start-rebel.cmd" in shop.text and shop.state() == closed


@windows
def test_a_computer_with_the_new_version_is_probably_the_wrong_one(shop):
    (shop.root / "move-to-server.cmd").touch()
    assert shop.run() == 1 and "نسخهٔ جدید" in shop.text and shop.is_open and shop.calls == []
    # with --updated the mark alone closes it: the new start-rebel.cmd looks at it, and its updater wants its files as they are
    assert shop.run("--updated") == 0 and shop.state() == shop.before and (shop.data / "moved-to-server.json").exists()
    assert shop.run("--undo") == 0 and shop.is_open


@windows
def test_it_does_not_guess_the_folder(shop, tmp_path):
    env = {**os.environ, "USERPROFILE": str(tmp_path)}
    command = [str(shop.helper), "--console", "--yes", "--desktop", str(shop.desktop)]
    done = subprocess.run(command, env=env, input=b"", capture_output=True, timeout=60)
    assert done.returncode == 1 and "پوشهٔ برنامه پیدا نشد" in done.stdout.decode("utf-8") and shop.is_open
    shutil.copy(HELPER, shop.root)  # beside start-rebel.cmd it needs no more words
    done = subprocess.run([str(shop.root / HELPER.name), *command[1:]], env=env, input=b"", capture_output=True, timeout=120)
    assert done.returncode == 0 and not shop.is_open


def test_the_file_is_one_that_windows_reads_right():
    assert b"\n" not in RAW.replace(b"\r\n", b"") and not RAW.startswith(b"\xef\xbb\xbf")
    batch, script = SCRIPT.split("\r\n#:POWERSHELL:#\r\n")
    assert batch.isascii() and batch.endswith("exit /b %ERRORLEVEL%") and "#:POWERSHELL:#" not in script  # cmd stops there; the rest is PowerShell's


def test_it_never_touches_the_database():
    """The old version makes a new empty database when it finds none, so nothing here may move, rename or remove it."""
    lines = [line for line in SCRIPT.splitlines() if "shop.db" in line]
    assert len(lines) == 2 and "Test-Path" not in lines[1] and "'Open', 'Read', 'None'" in lines[1], lines
    changing = [line for line in SCRIPT.splitlines() if re.search(r"\b(Move|Rename|Remove)-Item\b", line)]
    assert changing and all(re.search(r"\$path|\$mark|\$folder-unfinished", line) for line in changing), changing
