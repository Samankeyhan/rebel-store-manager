"""Puts the code of the previous version back, whole, with nothing but git and Python's own library.
A power cut during an update can leave files of the new version at 0 bytes, or full of zeros, and the recovery is itself part of that code.
So every update copies this file to `data/logs/recover-update.py` before it changes anything. `recover-rebel.cmd` runs that copy: old code
first, then `python -m tools.update_app --recover` of that old code, which restores the database (recover.py). `--recover` runs it first too."""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]  # the same from tools/update_app and from data/logs
STATE = Path("data") / "logs" / "update-state.json"
DONE = "REBEL_CODE_IS_WHOLE"  # set for the second half, so that it does not do all this again
TRIES, WAIT = 3, 2  # a virus scanner may hold a file for a moment


class RepairError(Exception):
    pass


def git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "core.fsync=all", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")


def updater_alive(pid) -> bool:
    if not isinstance(pid, int) or sys.platform != "win32":
        return False
    found = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace").stdout or ""
    return pid != os.getpid() and re.search(rf'^"python[^"]*","{pid}"', found, re.M | re.I) is not None


def app_answers(logs: Path) -> bool:
    for name, key in (("rebel.pid.json", "port"), ("run-state.json", "last_port")):
        try:
            port = int(json.loads((logs / name).read_text(encoding="utf-8"))[key])
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as answer:
                return answer.status == 200
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return False


def new_files(root: Path, state: dict) -> list[str]:
    """The files that the new version has and the old one has not (an update of before this file did not write them down)."""
    if isinstance(state.get("added"), list):
        return state["added"]
    shown = git(root, "-c", "core.quotepath=false", "diff", "--no-renames", "--name-only", "--diff-filter=A", state["old_head"], state.get("new_head") or "HEAD")
    return shown.stdout.splitlines()


def remove_new_files(root: Path, names: list[str]) -> list[str]:
    """`git reset` leaves them behind when a pull broke half-way, and the old app would apply a new migration it finds. Exactly these are
    removed, nothing else that lies in the folder. Returns those that could not be removed."""
    stuck = []
    for name in names:
        parts = Path(name).parts
        if not parts or Path(name).is_absolute() or ".." in parts or parts[0] in ("data", ".git", ".venv"):
            continue
        path = root / name
        for attempt in range(TRIES):
            try:
                path.unlink(missing_ok=True)
                break
            except OSError:
                if attempt == TRIES - 1:
                    stuck.append(name)
                else:
                    time.sleep(WAIT)
        for folder in path.parents:
            if folder == root:
                break
            try:
                folder.rmdir()  # only when nothing is left in it
            except OSError:
                break
    return stuck


def make_whole(root: Path) -> bool:
    """True when the old code was put back; False when there was no reason to touch it."""
    try:
        state = json.loads((root / STATE).read_text(encoding="utf-8"))
        old, step = state["old_head"], state["step"]
    except (OSError, ValueError, KeyError, TypeError):
        return False  # no interrupted update; recover.py says so
    if step < 5 or state.get("restarted") or not re.fullmatch(r"[0-9a-f]{40}", old):
        return False
    if updater_alive(state.get("pid")) or app_answers((root / STATE).parent):
        return False  # recover.py refuses, or finds that nothing must be undone
    folder = root / ".git"
    for left in list(folder.rglob("*.lock")):
        left.unlink(missing_ok=True)  # with one of these left, git refuses for ever
    (folder / "index").unlink(missing_ok=True)  # git's list of sizes and times: without it git writes every file anew
    if git(root, "rev-parse", "--verify", "-q", "HEAD^{commit}").returncode != 0:
        (folder / "refs" / "heads" / "main").write_text(old + "\n", encoding="ascii", newline="\n")  # updates only run on main
    for attempt in range(TRIES):
        reset = git(root, "reset", "-q", "--hard", old)
        if reset.returncode == 0:
            break
        time.sleep(WAIT)
    if reset.returncode != 0:
        raise RepairError(reset.stderr.strip()[-500:])
    stuck = remove_new_files(root, new_files(root, state))
    if stuck:
        raise RepairError("these files are in use by another program: " + ", ".join(stuck))
    for part in ("api", "config", "db", "pdf", "tools"):  # what Python compiled from the files may be broken as well
        for cache in (root / part).rglob("__pycache__/*.pyc"):
            cache.unlink(missing_ok=True)
    return True


def before_recover(root: Path = ROOT) -> None:
    """The first half. Ends the program when it fails: the second half would run from broken files."""
    if os.environ.get(DONE):
        return
    try:
        if make_whole(root):
            print("The files of the previous version are back in place.", flush=True)
    except (OSError, RepairError) as exc:
        print(f"THE FILES OF THE PREVIOUS VERSION COULD NOT BE PUT BACK: {exc}\nClose all other programs and run this again. Your data was not touched by this.")
        sys.exit(2)


if __name__ == "__main__":
    before_recover()
    command = [sys.executable, "-m", "tools.update_app", "--recover", *sys.argv[1:]]
    sys.exit(subprocess.run(command, cwd=ROOT, env={**os.environ, DONE: "1"}).returncode)
