"""tools/pull_backups/pull-backups.ps1: the functions of the real script, in the Windows PowerShell of the PCs. Only the connection is played:
Invoke-Sftp reads a folder. Real SSH, the hourly command and the popup were tried by hand (docs/RUNNING-server.md)."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from db.connection import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "tools" / "pull_backups" / "pull-backups.ps1"
windows = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows PowerShell")

PLAY = r"""
$ErrorActionPreference = 'Stop'
. '{script}'
$Folder = '{pc}'; $Database = "$Folder\database"; $Rebuild = "$Folder\rebuild"; $Program = "$Folder\program"; $Incoming = "$Program\incoming"
$LogFile = "$Program\log.txt"; $StateFile = "$Program\state.json"; $Quiet = $true; $script:Fetched = 0; $script:Damaged = @()
$env:REBEL_NO_POPUP = '1'
$Database, $Rebuild, $Incoming | ForEach-Object {{ New-Item -ItemType Directory -Force -Path $_ | Out-Null }}
$script:Calls = 0
function Invoke-Sftp([string[]]$Commands) {{
    $script:Calls++; $out = @()
    foreach ($command in $Commands) {{
        if ($command -match '^ls -1 (\w+)$') {{ $where = $Matches[1]; $out += "sftp> $command"; $out += @(Get-ChildItem "{server}\$where" | ForEach-Object {{ "$where/$($_.Name)" }}) }}
        elseif ($command -match '^get (.+)$') {{ Copy-Item "{server}\$($Matches[1])" $Incoming }}
        if ($script:Calls -eq $CutAt) {{ return @{{ Code = 255; Out = $out; Err = 'Connection closed' }} }}
    }}
    return @{{ Code = 0; Out = $out; Err = '' }}
}}
$CutAt = 0
{body}
"""


@pytest.fixture
def pc(tmp_path):
    (tmp_path / "server" / "database").mkdir(parents=True)
    (tmp_path / "server" / "rebuild").mkdir()

    def play(body: str) -> str:
        path = tmp_path / "play.ps1"
        text = PLAY.format(script=SCRIPT, pc=tmp_path / "pc", server=tmp_path / "server", body=body)
        path.write_text(text, encoding="utf-8-sig")
        done = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    play.server, play.here = tmp_path / "server", tmp_path / "pc"
    return play


def put(folder: Path, name: str, content: bytes = b"data", good: bool = True) -> None:
    (folder / name).write_bytes(content)
    digest = hashlib.sha256(content).hexdigest() if good else "0" * 64
    (folder / f"{name}.sha256").write_text(f"{digest}  {name}\n", newline="\n")


def names(folder: Path) -> set[str]:
    return {path.name for path in folder.iterdir() if path.suffix != ".sha256"}


@windows
def test_it_fetches_what_is_new_and_deletes_nothing_that_the_server_lost(pc):
    put(pc.server / "database", "daily-2026-12-26-061900.db", b"one")
    put(pc.server / "database", "daily-2026-12-26-121900.db", b"two")
    put(pc.server / "rebuild", "rebel-release-2026-12-01-aaaaaaaa.tar")
    put(pc.server / "rebuild", "certificate.tar", b"old")
    pc("Copy-Backups")
    assert names(pc.here / "database") == {"daily-2026-12-26-061900.db", "daily-2026-12-26-121900.db"}
    for path in (pc.server / "database").iterdir():
        path.unlink()
    put(pc.server / "rebuild", "certificate.tar", b"new")
    out = pc("Copy-Backups; $script:Fetched")
    assert len(names(pc.here / "database")) == 2 and out.strip() == "1"
    assert (pc.here / "rebuild" / "certificate.tar").read_bytes() == b"new"


@windows
def test_a_damaged_or_unfinished_file_is_not_kept_and_the_others_are(pc):
    put(pc.server / "database", "daily-2026-12-26-181900.db", good=False)
    put(pc.server / "database", "daily-2026-12-26-121900.db")
    (pc.server / "database" / "daily-2026-12-26-182000.db").write_bytes(b"its checksum is not there yet")
    out = pc("try { Copy-Backups } catch { $_.Exception.Message }")
    assert names(pc.here / "database") == {"daily-2026-12-26-121900.db"} and "daily-2026-12-26-181900.db" in out


@windows
def test_a_connection_that_breaks_keeps_what_arrived(pc):
    for hour in range(8):
        put(pc.server / "database", f"daily-2026-12-26-0{hour}1900.db", str(hour).encode())
    out = pc("$CutAt = 3; try { Copy-Backups } catch { $_.Exception.Message }")
    assert "did not answer" in out and len(names(pc.here / "database")) == 5  # the first group, the newest ones
    pc("Copy-Backups")
    assert len(names(pc.here / "database")) == 8


@windows
def test_old_copies_are_thinned_out_by_their_own_age(pc):
    body = """
$all = 0..400 | ForEach-Object { $day = [datetime]::new(2026, 12, 27).AddDays(-$_); 0, 6, 12, 18 | ForEach-Object { 'daily-' + $day.AddHours($_).ToString('yyyy-MM-dd-HHmmss') + '.db' } }
$kept = @(Select-Kept $all ([datetime]::new(2026, 12, 27, 20, 0, 0)))
$again = @(Select-Kept $kept ([datetime]::new(2026, 12, 27, 20, 0, 0)))
$future = @(Select-Kept $all ([datetime]::new(2036, 1, 1)))
$past = @(Select-Kept ($all + 'daily-2035-01-01-000000.db') ([datetime]::new(2026, 12, 27, 20, 0, 0)))
@{ kept = $kept; again = $again.Count; future = $future.Count; past = $past.Count; none = @(Select-Kept @('notes.txt') (Get-Date)).Count } | ConvertTo-Json
"""
    found = json.loads(pc(body))
    kept = found["kept"]
    assert found["again"] == found["future"] == len(kept) and found["none"] == 0  # stable, whatever the clocks say
    assert abs(found["past"] - len(kept)) <= 2  # one file from the future does not make all others old
    assert len([n for n in kept if n >= "daily-2026-12-14"]) == 14 * 4
    assert len([n for n in kept if n.startswith("daily-2026-11-1")]) == 10  # one a day
    assert len([n for n in kept if n < "daily-2026-10-01"]) == 11 and "daily-2026-03-31-180000.db" in kept  # the last one of each month


@windows
@pytest.mark.parametrize("hours, failures, warned, expected", [(5, 9, "", False), (30, 0, "", True), (30, 1, "", False), (30, 3, "", True), (30, 3, "today", False)])
def test_when_it_warns(pc, hours, failures, warned, expected):
    day = "(Get-Date -Format 'yyyy-MM-dd')" if warned else "''"
    pc(f"Show-Warning @{{ failures = {failures}; warned = {day} }} ('daily-' + (Get-Date).AddHours(-{hours}).ToString('yyyy-MM-dd-HHmmss') + '.db')")
    log = pc.here / "program" / "log.txt"
    assert (log.exists() and "WARNING" in log.read_text(encoding="utf-8-sig")) == expected


@windows
def test_the_hourly_task_catches_up_and_shows_no_window(pc):
    out = pc("$p = Get-TaskParts; $p.Action.Execute; $p.Action.Arguments; $p.Trigger.Repetition.Interval; $p.Settings.StartWhenAvailable; $p.Settings.DisallowStartIfOnBatteries")
    execute, arguments, every, catches_up, only_on_power = out.split("\n")[:5]
    assert execute.strip().endswith("conhost.exe") and arguments.startswith("--headless powershell.exe") and "-Quiet" in arguments
    assert (every.strip(), catches_up.strip(), only_on_power.strip()) == ("PT1H", "True", "False")


def test_the_two_files_work_without_the_project():
    """The script holds Persian, so Windows PowerShell needs the mark at its start; the .cmd looks for it beside itself too."""
    assert SCRIPT.read_bytes().startswith(b"\xef\xbb\xbf")
    command = (PROJECT_ROOT / "pull-backups.cmd").read_text(encoding="ascii")
    assert r"%~dp0pull-backups.ps1" in command and r"tools\pull_backups\pull-backups.ps1" in command and "python" not in command.lower()


def test_no_name_is_used_for_two_things():
    """PowerShell does not tell $RELEASES from $releases."""
    import re

    text = SCRIPT.read_text(encoding="utf-8-sig")
    constants = set(re.findall(r"^\$([A-Z_]{3,}) =", text, re.M)) | set(re.findall(r"; \$([A-Z_]{3,}) =", text))
    others = set(re.findall(r"\$(\w+)", text)) - constants
    assert not {name.lower() for name in constants} & {name.lower() for name in others}


@pytest.mark.skipif(shutil.which("powershell.exe") is None, reason="needs Windows PowerShell")
def test_the_script_can_be_read_by_windows_powershell():
    code = "$e = $null; [void][Management.Automation.Language.Parser]::ParseFile($args[0], [ref]$null, [ref]$e); $e.Count"
    done = subprocess.run(["powershell.exe", "-NoProfile", "-Command", f"& {{ {code} }} '{SCRIPT}'"], capture_output=True, text=True)
    assert done.stdout.strip() == "0", done.stdout
