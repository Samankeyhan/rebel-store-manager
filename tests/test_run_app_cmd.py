"""The double-click files start-rebel.cmd and stop-rebel.cmd: their text, and (on Windows) one real run of each on a temp database."""

import os
import shutil
import subprocess
import sys

import pytest

from db.connection import PROJECT_ROOT, init_db
from tools.run_app import procs
from tools.update_app.log import STATE_FILE, write_state
from tests.test_run_app_process import make_out


def test_the_cmd_files_check_the_environment_and_call_the_module():
    start = (PROJECT_ROOT / "start-rebel.cmd").read_bytes()
    stop = (PROJECT_ROOT / "stop-rebel.cmd").read_bytes()
    for text in (start, stop):
        assert b"\r\n" in text and b"\n" not in text.replace(b"\r\n", b"")  # Windows line endings
        assert b'cd /d "%~dp0"' in text and b".venv\\Scripts\\python.exe" in text
    assert b"-m tools.run_app %*" in start and b"pip install -r requirements.txt" in start
    assert b"-m tools.run_app --stop" in stop


@pytest.mark.skipif(sys.platform != "win32", reason="runs the Windows .cmd files")
@pytest.mark.parametrize("left, starts", [
    (None, True),
    ({"step": 9, "restarted": True}, True),  # that update had finished
    ({"step": 3, "restarted": False}, False),
    ({"step": 7, "restarted": False}, False),
    (b"", False),
    (bytes(300), False),  # what a power cut can leave of a file
])
def test_start_refuses_while_an_update_is_unfinished(tmp_path, left, starts):
    """In a folder without Python: past the check it says that the environment is missing."""
    folder = tmp_path / "a folder with spaces"
    logs = folder / "data" / "logs"
    logs.mkdir(parents=True)
    shutil.copy(PROJECT_ROOT / "start-rebel.cmd", folder)
    if isinstance(left, dict):
        write_state(logs, left)
    elif left is not None:
        (logs / STATE_FILE).write_bytes(left)
    done = subprocess.run(["cmd", "/c", r".\start-rebel.cmd"], cwd=folder, input=b"\n", capture_output=True, timeout=60)
    text = done.stdout.decode("utf-8", "replace")
    assert ("The Python environment was not found" in text) == starts, text
    assert ("THE APP WAS NOT STARTED" in text and "double-click recover-rebel.cmd" in text and done.returncode == 1) == (not starts), text
    assert (logs / STATE_FILE).exists() == (left is not None)


@pytest.mark.skipif(sys.platform != "win32", reason="runs the Windows .cmd files")
def test_the_cmd_files_start_and_stop_the_real_app_on_a_temp_database(tmp_path):
    work = tmp_path / "practice"
    work.mkdir()
    db = work / "shop.db"
    init_db(str(db))
    out = make_out(tmp_path / "out", git=None)
    env = {**os.environ, "REBEL_DB": str(db), "REBEL_FRONTEND_DIR": str(out)}
    info = None
    start = subprocess.run(
        ["cmd", "/c", r".\start-rebel.cmd", "--no-browser", "--port", "8360"],
        cwd=PROJECT_ROOT, env=env, input=b"\n", capture_output=True, timeout=120,
    )
    try:
        text = start.stdout.decode("utf-8", "replace")
        info = procs.read_pid(work / "logs")
        assert start.returncode == 0, text
        assert info is not None and procs.health_ok(info["port"], timeout=5), text
        assert "Rebel Store Manager is running." in text and str(db) in text
    finally:
        stop = subprocess.run(
            ["cmd", "/c", r".\stop-rebel.cmd"], cwd=PROJECT_ROOT, env=env, input=b"\n", capture_output=True, timeout=120
        )
        if info is not None and procs.health_ok(info["port"], timeout=1):  # never leave a test server behind
            for pid in (info["pid"], info.get("launcher")):
                if pid:
                    procs.kill_tree(pid)
    assert stop.returncode == 0, stop.stdout.decode("utf-8", "replace")
    assert procs.read_pid(work / "logs") is None and procs.health_ok(info["port"], timeout=1) is False
