"""Everything the updater touches outside itself, in one place; tests replace the methods with fakes.
Every module the updater needs is imported here and in `__main__` before any step runs: after `git pull` the files on disk are the
NEW version, and a lazy import would mix old and new code. The updater that runs is therefore always the previous version."""

import os
import shutil
import subprocess
import sys
import time
import zipfile
from argparse import Namespace
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

from db.backup import make_backup
from db.connection import PROJECT_ROOT
from tools.go_live_reset.__main__ import lock_problem, server_running
from tools.run_app import __main__ as run_app
from tools.run_app import frontend, procs

DB_RELATIVE = Path("data") / "shop.db"
PRE_UPDATE = Path("backups") / "pre-update"
MOVED = "moved-to-server.json"  # beside the database: the data lives on the server now (tools/server/move.py)
UTF8_ENV = {"PYTHONUTF8": "1"}


@dataclass
class Ctx:
    root: Path = PROJECT_ROOT
    env: dict = field(default_factory=lambda: dict(os.environ))
    out: Callable[[str], None] = print
    ask: Callable[[str], str] = input
    run: Callable = subprocess.run
    which: Callable = shutil.which
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], datetime] = datetime.now
    python: str = sys.executable
    pid: int = field(default_factory=os.getpid)
    port: int = 8000
    no_browser: bool = False

    # What the messages tell the reader to do; the server's updater (tools/server/update.py) has its own words.
    recover_command = "recover-rebel.cmd  (or: .venv\\Scripts\\python -m tools.update_app --recover)"
    recover_guide = "docs/RUNNING.md section 6b"
    rollback_guide = "docs/RUNNING.md section 6a"
    stop_command = "stop-rebel.cmd"
    start_command = "start-rebel.cmd"
    # True: a rollback puts the screens back even when HEAD did not move (the server, where that takes a second).
    always_reset = False
    coming_back = False

    @property
    def db(self) -> Path:
        return (self.root / DB_RELATIVE).resolve()

    @property
    def logs(self) -> Path:
        return self.db.parent / "logs"

    @property
    def moved(self) -> Path:
        return self.db.parent / MOVED

    @property
    def venv_python(self) -> Path:
        return self.root / ".venv" / "Scripts" / "python.exe"

    # ------------------------------------------------------------------ git / processes

    def command(self, command: list[str], cwd: Path | None = None, timeout: float = 1800, extra_env: dict | None = None):
        """Run a command, text output captured; a program that cannot start gives returncode 127 instead of raising."""
        env = dict(self.env)
        env.update(UTF8_ENV)
        env.update(extra_env or {})
        try:
            return self.run(command, cwd=str(cwd or self.root), capture_output=True, text=True, encoding="utf-8",
                            errors="replace", env=env, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as exc:
            return SimpleNamespace(returncode=127, stdout="", stderr=f"{type(exc).__name__}: {exc}")

    def git(self, *args: str):
        # core.fsync: a power cut must not leave git's own files empty. The files of the code are repair.py's business.
        return self.command(["git", "-c", "core.fsync=all", *args], timeout=600)

    def integrity(self, db: Path) -> tuple[int, str]:
        result = self.command([self.python, "-m", "tools.integrity_check", "--db", str(db)])
        return result.returncode, (result.stdout or "") + (result.stderr or "")

    def migrate(self, db: Path) -> tuple[int, str]:
        """Apply the pending migrations in a FRESH python process, so the code that was just pulled runs init_db."""
        result = self.command([self.python, "-m", "tools.update_app.migrate", "--db", str(db)])
        return result.returncode, (result.stdout or "") + (result.stderr or "")

    # ------------------------------------------------------------------ the incoming version, tried on a copy (precheck.py)

    def export_version(self, commit: str, folder: Path) -> str | None:
        """The tracked files of `commit` into `folder` (git archive: the project folder is not touched). An error text, or None."""
        archive = folder.parent / "incoming.zip"
        result = self.command(["git", "archive", "--format=zip", f"--output={archive}", commit], timeout=600)
        if result.returncode != 0:
            return (result.stderr or "").strip()[-300:] or "git archive failed"
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(folder)
        return None

    def _run_in(self, folder: Path, db: Path, module: str, timeout: float) -> tuple[int, str]:
        """`python -m module --db db` with the code of `folder` (not of the project folder)."""
        env = {"REBEL_DB": str(db), "PYTHONPATH": str(folder), "PYTHONDONTWRITEBYTECODE": "1"}
        result = self.command([self.python, "-m", module, "--db", str(db)], cwd=folder, timeout=timeout, extra_env=env)
        return result.returncode, (result.stdout or "") + (result.stderr or "")

    def integrity_in(self, folder: Path, db: Path, timeout: float) -> tuple[int, str]:
        return self._run_in(folder, db, "tools.integrity_check", timeout)

    def migrate_in(self, folder: Path, db: Path, timeout: float) -> tuple[int, str]:
        return self._run_in(folder, db, "tools.update_app.migrate", timeout)

    def pip_install(self) -> tuple[int, str]:
        result = self.command([self.python, "-m", "pip", "install", "-r", "requirements.txt"])
        return result.returncode, (result.stdout or "") + (result.stderr or "")

    def npm_ci(self) -> tuple[int, str]:
        npm = self.which("npm")
        if npm is None:
            return 127, "npm was not found (install Node.js LTS from https://nodejs.org)"
        result = self.command([npm, "ci"], cwd=self.root / "frontend")
        return result.returncode, (result.stdout or "") + (result.stderr or "")

    def build_screens(self, head: str | None) -> None:
        """npm run build for the code now on disk. Raises frontend.BuildError."""
        out_dir = Path(self.env.get("REBEL_FRONTEND_DIR") or self.root / "frontend" / "out")
        frontend.build(self.root, out_dir, self.logs / "build.log", head, self.which, self.run, self.env)

    # ------------------------------------------------------------------ the app

    def app_info(self) -> dict | None:
        return procs.read_pid(self.logs)

    def app_is_ours(self, info: dict) -> bool:
        return procs.is_ours(info, self.run)

    def image_of(self, pid: int) -> str | None:
        return procs.tasklist_image(pid, self.run)

    def remove_pid_file(self) -> None:
        procs.remove_pid(self.logs)

    def stop_app(self) -> int:
        return procs.stop(self.logs, self.out, self.run)

    def start_app(self) -> int:
        """After the move to the server the data here is old: the app is started to see that it runs, and closed again."""
        old = self.moved.exists() and not self.coming_back
        code = self._start(no_browser=self.no_browser or old)
        if code == 0 and old:
            self.stop_app()
            self.out("The app runs, and was closed again: the shop's data is on the server now (back-to-laptop.cmd brings it back).")
        return code

    def _start(self, no_browser: bool) -> int:
        args = Namespace(rebuild=False, no_browser=no_browser, port=self.port, stop=False)
        env = dict(self.env)
        env["REBEL_DB"] = str(self.db)
        inner = run_app.Ctx(root=self.root, env=env, out=self.out, which=self.which, run=self.run, python=self.python)
        try:
            return run_app.start(args, inner)
        except run_app.StartError as exc:
            self.out(str(exc))
            return exc.code

    def healthy(self) -> bool:
        """The app answers /api/health on the port its pid file names (or the one it used last)."""
        info = self.app_info()
        port = info["port"] if info else procs.last_port(self.logs)
        return port is not None and procs.health_ok(port)

    def other_server(self) -> str | None:
        """Why a server of this app seems to be running on this database (checked after our own stop), or None."""
        return server_running(self.db)

    def db_lock_problem(self) -> str | None:
        return lock_problem(self.db)

    def make_backup(self, folder: Path, keep: int) -> dict:
        return make_backup(self.db, backups_dir=folder, keep=keep)

    def process_alive(self, pid: int) -> bool:
        image = self.image_of(pid)
        return image is not None and image.lower().startswith("python")
