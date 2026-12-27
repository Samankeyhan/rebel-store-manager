"""tools/update_app: a pull that breaks half-way and a power cut that empties files, with a REAL git repository (a clone and its origin).
Both were first seen for real on the Ubuntu test server: the new migration that a broken pull left behind was applied by the old app, and
modules at 0 bytes kept `--recover` itself from starting. Integrity check, migrate, packages, screens and the app are fakes."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from db.connection import PROJECT_ROOT
from tests.update_app_harness import Args, FakeCtx, change_database, make_root, sha
from tools.update_app import log as logmod
from tools.update_app.context import Ctx
from tools.update_app.recover import recover
from tools.update_app.steps import run_update

OLD_RECOVER = "import sys\nprint('RECOVER OF THE OLD VERSION', *sys.argv[1:])\n"
WINDOWS = sys.platform == "win32"


def git(cwd: Path, *args: str) -> str:
    settings = ["-c", "user.name=t", "-c", "user.email=t@example.test", "-c", "core.autocrlf=false", "-c", "init.defaultBranch=main"]
    return subprocess.run(["git", *settings, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class PowerCut(BaseException):
    """Nothing in the updater may catch this, as nothing catches a real one."""


class Laptop(FakeCtx):
    """The fakes of the harness, but git is real. `at` is called with the name of each git command, after it ran."""

    def git(self, *args):
        self.calls.append("git " + " ".join(args[:3]))
        result = Ctx.git(self, *args)
        self.at(args[0])
        return result

    def at(self, command: str) -> None:
        pass

    @property
    def commit(self) -> str:
        return git(self.root, "rev-parse", "HEAD")


@pytest.fixture
def laptop(tmp_path) -> Laptop:
    source = tmp_path / "source"
    for name, text in {".gitignore": "data/\n.venv/\n__pycache__/\n", "a_first.txt": "old", "api/serve.py": "old = 1\n", "requirements.txt": "one\n",
                       "migrations/022_old.sql": "-- old\n", "tools/__init__.py": "", "tools/update_app/__init__.py": "",
                       "tools/update_app/__main__.py": OLD_RECOVER, "tools/update_app/recover.py": "old = 1\n"}.items():
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_bytes(text.encode())
    git(source, "init", "-q")
    git(source, "add", "-A")
    git(source, "commit", "-qm", "old")
    root = make_root(tmp_path)
    git(tmp_path, "clone", "-q", "--no-checkout", str(source), "cloned")
    shutil.move(tmp_path / "cloned" / ".git", root / ".git")
    git(root, "config", "core.autocrlf", "false")
    git(root, "reset", "-q", "--hard")
    for name, text in {"a_first.txt": "new", "api/serve.py": "new = 1\n", "requirements.txt": "one\ntwo\n", "migrations/023_new.sql": "-- new\n",
                       "a_new_folder/deep/x.txt": "x", "tools/update_app/__main__.py": "new = 1\n", "tools/update_app/recover.py": "new = 1\n"}.items():
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_bytes(text.encode())
    git(source, "add", "-A")
    git(source, "commit", "-qm", "new")
    ctx = Laptop(root)
    ctx.pid = 4  # never a python process: for the recovery the updater is dead, while the test that plays it goes on
    ctx.old, ctx.new = git(root, "rev-parse", "HEAD"), git(source, "rev-parse", "HEAD")
    ctx.migrate_result = (0, "APPLIED 023_new.sql\nMIGRATION OK\n")
    return ctx


def files(root: Path) -> dict[str, bytes]:
    """Everything in the folder that belongs to the code; not what Python itself keeps of the code that it ran."""
    outside = {".git", ".venv", "data"}
    files = [p for p in root.rglob("*") if p.is_file() and p.relative_to(root).parts[0] not in outside and p.parent.name != "__pycache__"]
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in files}


def cut_the_power(laptop: Laptop, step: int) -> None:
    """The update reaches `step`, and then nothing of the updater runs any more."""
    def stop(*args):
        raise PowerCut

    if step == 5:
        laptop.at = lambda command: stop() if command == "pull" else None
    elif step == 6:
        laptop.pip_install = stop
    else:
        laptop.migrate_effect = lambda db: (change_database(db), stop())
    with pytest.raises(PowerCut):
        run_update(Args(yes=True), laptop)
    assert logmod.read_state(laptop.logs)["step"] == step


def spoil(laptop: Laptop, how: str) -> None:
    """What the disk can hold after a power cut: files with the right name and nothing, or only zeros, in them."""
    for name in git(laptop.root, "diff", "--name-only", laptop.old, laptop.new).splitlines():
        path = laptop.root / name
        if path.is_file():
            stat = path.stat()
            path.write_bytes(b"" if how == "empty" else bytes(stat.st_size))
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))  # the same size and time as git remembers
    if how == "git too":
        (laptop.root / ".git" / "index").write_bytes(b"")
        (laptop.root / ".git" / "index.lock").write_bytes(b"")
        (laptop.root / ".git" / "refs" / "heads" / "main").write_bytes(b"")


def start_recovery(laptop: Laptop) -> subprocess.CompletedProcess:
    """What recover-rebel.cmd starts, in a process of its own: nothing of the updater that was running is left in memory."""
    script = laptop.logs / "recover-update.py"
    return subprocess.run([sys.executable, "-I", str(script), "--no-browser"], cwd=laptop.root, capture_output=True, text=True, timeout=60)


# ------------------------------------------------------------------ a pull that breaks half-way


@pytest.mark.skipif(not WINDOWS, reason="only Windows refuses to replace a file that a program has open")
def test_a_file_that_is_open_breaks_the_pull_and_nothing_of_the_new_version_stays(laptop):
    before, database = files(laptop.root), sha(laptop.db)
    with open(laptop.root / "tools" / "update_app" / "recover.py"):  # an editor, a virus scanner ...
        assert run_update(Args(yes=True), laptop) == 1
    assert "git pull failed" in laptop.text and "Rolled back to" in laptop.text and laptop.calls[-1] == "start"
    assert files(laptop.root) == before, "the old app would apply a migration that is left here"
    assert laptop.commit == laptop.old and git(laptop.root, "status", "--porcelain") == "" and sha(laptop.db) == database
    laptop.lines.clear()
    assert run_update(Args(yes=True), laptop) == 0 and laptop.commit == laptop.new  # and the next try goes in


def test_a_pull_that_failed_half_way_leaves_no_new_files_and_touches_no_others(laptop):
    before = files(laptop.root)

    def half(command):
        if command == "pull":
            git(laptop.root, "reset", "-q", "--soft", laptop.old)
            git(laptop.root, "reset", "-q")  # git knows only the old version; the files are those of the new one
            (laptop.root / "a note of the owner.txt").write_text("written while the update ran")

    laptop.at = half
    laptop.pull = None
    original = laptop.git
    laptop.git = lambda *args: _failed(original(*args)) if args[0] == "pull" else original(*args)
    assert run_update(Args(yes=True), laptop) == 1 and "Nothing in your data changed" in laptop.text
    left = files(laptop.root)
    assert left.pop("a note of the owner.txt") and left == before
    assert not (laptop.root / "a_new_folder").exists()


def _failed(result):
    result.returncode = 1
    return result


def test_a_new_migration_that_cannot_be_removed_keeps_the_app_closed(laptop, monkeypatch):
    from tools.update_app import repair

    laptop.git = lambda *args, _git=laptop.git: _failed(_git(*args)) if args[0] == "pull" else _git(*args)
    unlink = Path.unlink
    held = lambda path, **kwargs: (_ for _ in ()).throw(PermissionError("in use")) if path.suffix == ".sql" else unlink(path, **kwargs)
    monkeypatch.setattr(Path, "unlink", held)
    monkeypatch.setattr(repair, "WAIT", 0)
    assert run_update(Args(yes=True), laptop) == 2
    assert "THE ROLLBACK FAILED" in laptop.text and "migrations/023_new.sql" in laptop.text and "start" not in laptop.calls
    monkeypatch.setattr(Path, "unlink", unlink)
    laptop.calls.clear()
    assert recover(laptop) == 0 and laptop.calls[-1] == "start" and not (laptop.root / "migrations" / "023_new.sql").exists()


# ------------------------------------------------------------------ a power cut that empties files


@pytest.mark.parametrize("how", ["empty", "zeros", "git too"])
@pytest.mark.parametrize("step", [5, 6, 7])
def test_the_recovery_starts_and_puts_back_files_that_the_power_cut_emptied(laptop, step, how):
    before, database = files(laptop.root), sha(laptop.db)
    cut_the_power(laptop, step)
    spoil(laptop, how)
    result = start_recovery(laptop)
    assert "RECOVER OF THE OLD VERSION --recover --no-browser" in result.stdout, result.stdout + result.stderr  # whole again, and it was started
    assert files(laptop.root) == before and git(laptop.root, "status", "--porcelain") == "" and laptop.commit == laptop.old
    # the second half, by the recovery of the old version
    laptop.at, laptop.pid, laptop.calls = lambda command: None, laptop.pid + 1, []
    laptop.pip_install, laptop.migrate_effect = lambda: (laptop.calls.append("pip"), (0, ""))[1], None
    assert recover(laptop) == 0 and laptop.calls[-1] == "start" and sha(laptop.db) == (database if step == 5 else sha(_backup(laptop)))
    assert ("pip" in laptop.calls) == (step >= 6), "after step 6 the packages may be the new ones, although the code is the old one again"
    assert ("build " + laptop.old[0] in laptop.calls) == (step >= 6)
    assert not logmod.state_exists(laptop.logs) and not (laptop.logs / "recover-update.py").exists()


def _backup(laptop) -> Path:
    (found,) = (laptop.db.parent / "backups" / "pre-update").glob("daily-*.db")
    return found


def test_the_command_from_the_guide_repairs_first_too(laptop):
    """`python -m tools.update_app --recover`: only its first lines must be whole; everything it imports may be broken."""
    text = (PROJECT_ROOT / "tools" / "update_app" / "__main__.py").read_text(encoding="utf-8")
    first = [line for line in text.split('"""')[2].splitlines() if line.strip().startswith(("import", "from", "repair."))]
    assert first[:3] == ["import sys", "    from tools.update_app import repair", "    repair.before_recover()"]


@pytest.mark.parametrize("state", [{"step": 4}, {"step": 9, "restarted": True}, None])
def test_the_repair_leaves_the_code_alone_when_the_update_did_not_touch_it_or_had_finished(laptop, state):
    from tools.update_app import repair

    (laptop.root / "a_first.txt").write_text("changed by the owner")
    if state:
        logmod.write_state(laptop.logs, {"old_head": laptop.old, "new_head": laptop.new, "pid": 1, **state})
    assert repair.make_whole(laptop.root) is False
    assert (laptop.root / "a_first.txt").read_text() == "changed by the owner"


def test_the_repair_never_works_under_a_living_update_or_a_running_app(laptop, monkeypatch):
    from tools.update_app import repair

    logmod.write_state(laptop.logs, {"old_head": laptop.old, "new_head": laptop.new, "pid": 1, "step": 9})
    monkeypatch.setattr(repair, "updater_alive", lambda pid: pid == 1)
    assert repair.make_whole(laptop.root) is False
    monkeypatch.setattr(repair, "updater_alive", lambda pid: False)
    monkeypatch.setattr(repair, "app_answers", lambda logs: True)
    assert repair.make_whole(laptop.root) is False
    monkeypatch.setattr(repair, "app_answers", lambda logs: False)
    assert repair.make_whole(laptop.root) is True


def test_a_state_file_that_names_strange_files_removes_nothing_outside_the_code(laptop, tmp_path):
    from tools.update_app import repair

    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    assert repair.remove_new_files(laptop.root, ["../outside.txt", str(outside), "data/shop.db", ".git/config", "not there.txt"]) == []
    assert outside.exists() and laptop.db.exists() and (laptop.root / ".git" / "config").exists()


def test_the_repair_needs_nothing_but_python_itself():
    import ast

    tree = ast.parse((PROJECT_ROOT / "tools" / "update_app" / "repair.py").read_text(encoding="utf-8"))
    names = {(node.module if isinstance(node, ast.ImportFrom) else node.names[0].name).split(".")[0] for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))}
    assert names <= set(sys.stdlib_module_names)


def test_the_launcher_starts_the_copy_that_the_update_put_aside():
    data = (PROJECT_ROOT / "recover-rebel.cmd").read_bytes()
    assert data.count(b"\r\n") == data.count(b"\n")
    text = data.decode("ascii")
    assert "-I data\\logs\\recover-update.py" in text and "-m tools.update_app --recover" in text
    assert "recover-rebel.cmd" in Ctx.recover_command and "recover-rebel.cmd" in (PROJECT_ROOT / "docs" / "RUNNING.md").read_text(encoding="utf-8")


def test_the_state_file_names_the_new_files(laptop):
    cut_the_power(laptop, 5)
    state = json.loads((laptop.logs / logmod.STATE_FILE).read_text(encoding="utf-8"))
    assert state["added"] == ["a_new_folder/deep/x.txt", "migrations/023_new.sql"]
