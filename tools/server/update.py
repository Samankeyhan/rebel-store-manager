"""The safe update of the server: the nine steps of tools/update_app, with systemd and release files in place of Windows and npm.
`rebel-update` (server/files/rebel-update) is the command people use. It unpacks and checks a release into /srv/rebel/releases/<commit>,
makes its Python environment ready, and then runs this as the user `rebel`, outside the SSH session:
  python -m tools.server.update --plan COMMIT   what the release would bring (3 = already installed); changes nothing
  python -m tools.server.update --run           the update
  python -m tools.server.update --rehearse      try the release's migrations on a copy of the database; changes nothing
  python -m tools.server.update --recover       undo an update that was interrupted
What differs from Windows: `origin` is the bundle of the release; packages and screens come from the release (its activate.sh), so a
rollback needs no internet and no build; everything is written to the disk before the app starts; the app is started and stopped
through systemd (server/files/sudoers allows exactly that). Exit codes: 0 done, 1 refused or rolled back, 2 could not run."""

import argparse
import os
import shutil
import sys
import tempfile
from argparse import Namespace
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from tools.run_app import frontend, procs
from tools.update_app import log as logmod
from tools.update_app import recover as recovery
from tools.update_app import steps
from tools.update_app.context import Ctx
from tools.update_app.errors import CannotRun, Refused
from tools.update_app.fsutil import sha256_file, sqlite_copy
from tools.update_app.preflight import preflight

SERVICE = "rebel.service"
UP_TO_DATE = 3
START_SECONDS = 90


@dataclass
class ServerCtx(Ctx):
    sync: Callable[[], None] = getattr(os, "sync", lambda: None)
    proc: Path = Path("/proc")

    recover_command = "sudo rebel-update --recover"
    recover_guide = rollback_guide = "docs/RUNNING-server.md section 9"
    stop_command = "sudo systemctl stop rebel"
    start_command = "sudo systemctl start rebel"
    always_reset = True

    def __post_init__(self) -> None:
        self.python = str(self.venv_python)  # through the link .venv: after step 6 this is the new version's environment

    @property
    def venv_python(self) -> Path:
        return self.root / ".venv" / "bin" / "python"

    @property
    def releases(self) -> Path:
        return self.root.parent / "releases"

    # ------------------------------------------------------------------ code, packages, screens

    def git(self, *args: str):
        if args[0] == "reset":
            # A power cut leaves git's lock files behind, and git then refuses for ever. rebel-update lets one update run at a time.
            for left in (self.root / ".git").rglob("*.lock"):
                left.unlink(missing_ok=True)
        result = super().git(*args)
        if args[0] == "reset" and result.returncode == 0:
            # A pull that broke half-way leaves the NEW files behind, and the old app would apply a new migration it finds there.
            # Nothing else can be untracked: the update does not start when anything is. The data folder is never touched.
            return super().git("clean", "-ffdq", "-e", "/data/")
        return result

    def activate(self, commit: str) -> tuple[int, str]:
        script = self.releases / commit / "activate.sh"
        if not script.is_file():
            return 127, f"the release of version {commit[:10]} is not in {self.releases}"
        result = self.command(["bash", str(script)])
        return result.returncode, (result.stdout or "") + (result.stderr or "")

    def pip_install(self) -> tuple[int, str]:
        return 0, "comes with the release (activate.sh)"

    npm_ci = pip_install

    def build_screens(self, head: str | None) -> None:
        """Packages and screens of the code now on disk, both from its release."""
        code, text = self.activate(head or "unknown")
        if code != 0:
            raise frontend.BuildError(text.strip()[-600:] or f"activate.sh ended with {code}")

    def _run_in(self, folder: Path, db: Path, module: str, timeout: float) -> tuple[int, str]:
        """The incoming version is tried with its own packages, not with the installed ones."""
        installed, self.python = self.python, str(self.environment_of(folder))
        try:
            return super()._run_in(folder, db, module, timeout)
        finally:
            self.python = installed

    def environment_of(self, folder: Path) -> Path:
        name = sha256_file(folder / "server" / "requirements.lock")[:12]
        return self.root.parent / "venvs" / name / "bin" / "python"

    # ------------------------------------------------------------------ the app is a systemd service

    def service(self, *action: str):
        return self.command(["sudo", "-n", "/usr/bin/systemctl", *action, SERVICE], timeout=120)

    def service_state(self) -> tuple[str, str, int]:
        result = self.command(["systemctl", "show", SERVICE, "-p", "ActiveState", "-p", "SubState", "-p", "MainPID"], timeout=30)
        values = dict(line.split("=", 1) for line in (result.stdout or "").splitlines() if "=" in line)
        return values.get("ActiveState", "unknown"), values.get("SubState", ""), int(values.get("MainPID") or 0)

    def app_info(self) -> dict | None:
        state, _, pid = self.service_state()
        return None if state in ("inactive", "failed") else {"pid": pid, "port": self.port}

    def app_is_ours(self, info: dict) -> bool:
        return True

    def stop_app(self) -> int:
        result = self.service("stop")
        if result.returncode != 0:
            self.out((result.stderr or "").strip())
        return 2 if self.app_info() is not None else 0

    def start_app(self) -> int:
        self.sync()  # the new files must survive a power cut before anybody works with them
        self.service("reset-failed")
        result = self.service("start")
        if result.returncode == 0:
            for _ in range(START_SECONDS):
                if self.healthy():
                    return 0
                state, sub, _ = self.service_state()
                if state != "active" and sub != "start":
                    break  # it ended; systemd would only try the same again
                self.sleep(1)
        lines = self.command(["sudo", "-n", "/usr/bin/journalctl", "-u", SERVICE, "-n", "30", "--no-pager", "-o", "cat"], timeout=30)
        self.out("The app did not start. Its last lines:\n" + ((lines.stdout or "") + (result.stderr or "")).strip()[-3000:])
        self.service("stop")
        return 1

    def healthy(self) -> bool:
        return procs.health_ok(self.port)

    def process_alive(self, pid: int) -> bool:
        try:
            return b"tools.server.update" in (self.proc / str(pid) / "cmdline").read_bytes()
        except OSError:
            return False


# ---------------------------------------------------------------------- what rebel-update asks for


def settle(ctx: ServerCtx) -> bool:
    """An update that had finished when it was cut off needs nothing but the removal of its state file. True when that was it."""
    state = logmod.read_state(ctx.logs)
    if state is None:
        return False
    if isinstance(state.get("pid"), int) and state["pid"] != ctx.pid and ctx.process_alive(state["pid"]):
        return False
    if not state.get("restarted") and not (state.get("step") == 9 and ctx.healthy()):
        return False
    logmod.clear_state(ctx.logs)
    return True


def plan(ctx: ServerCtx, commit: str) -> int:
    steps.check_database_choice(ctx)
    steps.refuse_if_unfinished(ctx)
    if ctx.git("merge-base", "--is-ancestor", commit, "HEAD").returncode == 0:
        head = ctx.git("rev-parse", "HEAD").stdout.strip()
        if head != commit:
            raise Refused(f"The release ({commit[:10]}) is older than the version in use ({head[:10]}). Nothing was changed.")
        ctx.out(f"Already up to date ({commit[:10]}). Nothing to do.")
        return UP_TO_DATE
    found = preflight(ctx)
    if found.new_head != commit:
        raise CannotRun(f"the code in the release is {found.new_head[:10]}, not {commit[:10]}")
    if not (ctx.releases / found.old_head / "activate.sh").is_file():
        raise Refused(f"The release of the version in use ({found.old_head[:10]}) is not in {ctx.releases}, so an update could not be undone.")
    steps.confirm(ctx, Namespace(yes=True), found)
    return 0


def rehearse(ctx: ServerCtx) -> int:
    """tools.update_app --rehearse of the incoming version, on a copy, in a temporary folder."""
    found = preflight(ctx)
    if found.up_to_date:
        ctx.out(f"Already up to date ({found.old_head[:10]}). Nothing to rehearse.")
        return 0
    work = Path(tempfile.mkdtemp(prefix="rebel-rehearsal-"))
    try:
        folder, source = work / "incoming", work / "source.db"
        error = ctx.export_version(found.new_head, folder)
        if error is not None:
            raise CannotRun(f"the new version could not be extracted: {error}")
        sqlite_copy(ctx.db, source)
        env = {"PYTHONPATH": str(folder), "PYTHONDONTWRITEBYTECODE": "1", "REBEL_DB": str(source)}
        result = ctx.command([str(ctx.environment_of(folder)), "-m", "tools.update_app", "--rehearse", str(source)], cwd=folder, extra_env=env)
        ctx.out(((result.stdout or "") + (result.stderr or "")).strip())
        return result.returncode
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if work.exists():
            ctx.out(f"WARNING: could not remove {work}. It holds a copy of your data: delete that folder by hand.")


def main(argv: list[str] | None = None, ctx: ServerCtx | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="python -m tools.server.update", description="The safe update of the server (use rebel-update).")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", metavar="COMMIT")
    mode.add_argument("--run", action="store_true")
    mode.add_argument("--rehearse", action="store_true")
    mode.add_argument("--recover", action="store_true")
    args = parser.parse_args(argv)
    ctx = ctx or ServerCtx()
    try:
        settled = settle(ctx)
        if args.plan:
            return plan(ctx, args.plan)
        if args.rehearse:
            return rehearse(ctx)
        if args.recover:
            if settled:
                ctx.out("The update had finished; nothing to undo.")
                return 0 if ctx.healthy() else ctx.start_app()
            return recovery.recover(ctx)
        return steps.run_update(Namespace(yes=True, shown=True), ctx)
    except Refused as exc:
        ctx.out(str(exc))
        return 1
    except CannotRun as exc:
        ctx.out(f"It could not run: {exc}")
        return 2
    finally:
        ctx.sync()  # the removed state file too: it must not come back after a power cut


if __name__ == "__main__":
    sys.exit(main())
