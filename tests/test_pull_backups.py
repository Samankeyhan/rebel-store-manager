"""tools/pull_backups/pull-backups.ps1: the functions of the real script, in the Windows PowerShell of the PCs. Only the connection is played:
Invoke-Sftp reads a folder. Real SSH, the scheduled task, two PCs and the popup were tried by hand (docs/RUNNING-server.md)."""

import hashlib
import json
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from db.connection import PROJECT_ROOT
from db.jalali import to_jalali
from tools.server import domain

SCRIPT = PROJECT_ROOT / "tools" / "pull_backups" / "pull-backups.ps1"
windows = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows PowerShell")

PLAY = r"""
$ErrorActionPreference = 'Stop'
. '{script}'
$Folder = '{pc}'; $Database = "$Folder\database"; $Rebuild = "$Folder\rebuild"; $Program = "$Folder\program"; $Incoming = "$Program\incoming"
$LogFile = "$Folder\log.txt"; $StateFile = "$Program\state.json"; $Quiet = $true; $script:Fetched = 0; $script:Removed = 0; $script:Damaged = @()
$env:REBEL_NO_POPUP = '1'
$Database, $Rebuild, $Incoming | ForEach-Object {{ New-Item -ItemType Directory -Force -Path $_ | Out-Null }}
$script:Calls = 0; $script:Receipts = 0; $script:Waited = @()
function Start-Sleep([int]$Seconds) {{ $script:Waited += $Seconds }}
function Invoke-Sftp([string[]]$Commands, [string]$As = 'backups') {{
    $script:Calls++; $out = @()
    if ($script:Calls -le $DownFor) {{ return @{{ Code = 255; Out = @(); Err = $Trouble }} }}
    if ($As -eq 'receipt') {{ $script:Receipts++; return @{{ Code = 0; Out = @(); Err = '' }} }}
    foreach ($command in $Commands) {{
        if ($command -match '^ls -1 (\w+)$') {{ $where = $Matches[1]; $out += "sftp> $command"; $out += @(Get-ChildItem "{server}\$where" | ForEach-Object {{ "$where/$($_.Name)" }}) }}
        elseif ($command -match '^get (\S+)(?: (\S+))?$') {{
            $to = Join-Path $Incoming $(if ($Matches[2]) {{ $Matches[2] }} else {{ Split-Path -Leaf $Matches[1] }})
            Copy-Item "{server}\$($Matches[1])" $to
            if ($script:Calls -eq $CutAt) {{ [IO.File]::WriteAllBytes($to, [byte[]](1, 2)) }}   # the connection breaks in the middle of the file
        }}
        if ($script:Calls -eq $CutAt) {{ $script:Half = @(Get-ChildItem $Incoming | ForEach-Object {{ $_.Name }}); return @{{ Code = 255; Out = $out; Err = 'Connection closed' }} }}
    }}
    return @{{ Code = 0; Out = $out; Err = '' }}
}}
$CutAt = 0; $DownFor = 0; $Trouble = 'Connection timed out'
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
def test_a_half_file_never_looks_like_a_backup(pc):
    put(pc.server / "database", "daily-2026-12-26-061900.db", b"0123456789")
    out = pc("$CutAt = 2; try { Copy-Backups } catch { }; $script:Half")
    assert out.split() == ["daily-2026-12-26-061900.db.part"] and not list((pc.here / "database").iterdir())
    pc("Copy-Patiently @(1)")
    assert names(pc.here / "database") == {"daily-2026-12-26-061900.db"} and not list((pc.here / "program" / "incoming").iterdir())


@windows
def test_it_only_downloads_what_it_does_not_have(pc):
    for hour in range(4):
        put(pc.server / "database", f"daily-2026-12-26-0{hour}1900.db", str(hour).encode())
    pc("Copy-Backups")
    put(pc.server / "database", "daily-2026-12-26-041900.db", b"4")
    (pc.server / "database" / "daily-2026-12-26-001900.db").write_bytes(b"would be refused if it were fetched again")
    assert pc("Copy-Backups; $script:Fetched").strip() == "1"


@windows
@pytest.mark.parametrize("down, trouble, waits, receipts, done", [
    (0, "", [], 1, True), (2, "Connection timed out", [60, 300], 1, True), (99, "Could not resolve hostname", [60, 300, 900], 0, False),
    (99, "Permission denied (publickey)", [], 0, False), (99, "Host key verification failed", [], 0, False)])
def test_a_bad_connection_is_tried_again_after_a_while(pc, down, trouble, waits, receipts, done):
    put(pc.server / "database", "daily-2026-12-26-061900.db")
    found = json.loads(pc(f"$DownFor = {down}; $Trouble = '{trouble}'; $done = $true; try {{ Copy-Patiently $PATIENT }} catch {{ $done = $false }}; "
                          "@{ waits = $script:Waited; receipts = $script:Receipts; done = $done } | ConvertTo-Json"))
    assert (found["waits"], found["receipts"], found["done"]) == (waits, receipts, done)
    assert bool(names(pc.here / "database")) == done
    log = pc.here / "log.txt"
    assert (log.read_text(encoding="utf-8-sig").count("Again in") if log.exists() else 0) == len(waits)


@windows
def test_the_server_hears_of_it_only_when_everything_is_here(pc):
    put(pc.server / "database", "daily-2026-12-26-061900.db")
    put(pc.server / "database", "daily-2026-12-26-121900.db", good=False)
    out = pc("try { Copy-Patiently @(1) } catch { $_.Exception.Message }; $script:Receipts")
    assert "do not match" in out and out.split()[-1] == "0"


@windows
def test_four_weeks_stay_and_the_newest_of_each_month(pc):
    body = """
$all = 0..60 | ForEach-Object { $day = [datetime]::new(2026, 12, 27).AddDays(-$_); 0, 6, 12, 18 | ForEach-Object { 'daily-' + $day.AddHours($_).ToString('yyyy-MM-dd-HHmmss') + '.db' } }
$kept = @(Select-Kept $all ([datetime]::new(2026, 12, 27, 20, 0, 0)))
$again = @(Select-Kept $kept ([datetime]::new(2026, 12, 27, 20, 0, 0)))
$future = @(Select-Kept $all ([datetime]::new(2036, 1, 1)))
$past = @(Select-Kept ($all + 'daily-2035-01-01-000000.db') ([datetime]::new(2026, 12, 27, 20, 0, 0)))
$rare = @(Select-Kept @($all | Where-Object { $_ -match '-180000' } | Select-Object -Last 20) (Get-Date))
@{ kept = $kept; again = $again.Count; future = $future.Count; past = $past.Count; rare = $rare.Count; none = @(Select-Kept @('notes.txt') (Get-Date)).Count } | ConvertTo-Json
"""
    found = json.loads(pc(body))
    kept = found["kept"]
    weeks = [name for name in kept if name >= "daily-2026-11-29-180000.db"]
    # Aban 1405 ended on 21 November 2026: its last backup stays for ever. The newest ones of Azar and Dey are within the 4 weeks
    assert len(weeks) == 28 * 4 + 1 and sorted(set(kept) - set(weeks)) == ["daily-2026-11-21-180000.db"] and found["none"] == 0
    assert found["again"] == found["future"] == len(kept) and found["rare"] == 20  # stable, whatever the clocks say; ages count from the newest copy
    assert abs(found["past"] - len(kept)) <= 2  # one file from the future does not make all others old


@windows
def test_old_copies_go_with_their_checksums(pc):
    pc("")
    for day in range(1, 11):
        put(pc.here / "database", f"daily-2026-10-{day:02}-061900.db")
        put(pc.server / "database", f"daily-2026-12-{day:02}-061900.db")
    assert pc("Copy-Backups; $script:Removed").strip() == "9"
    assert len(list((pc.here / "database").iterdir())) == 22  # each with its checksum
    assert {name for name in names(pc.here / "database") if "2026-12" not in name} == {"daily-2026-10-10-061900.db"}  # the newest one of Mehr


@windows
def test_after_a_year_and_a_half_there_is_one_of_each_past_jalali_month(pc):
    """Day by day, as the PC does it: what is here and one new backup. Then compared with the app's own calendar."""
    first = date(2026, 12, 27)
    found = json.loads(pc("""$kept = @()
0..540 | ForEach-Object { $at = [datetime]::new(2026, 12, 27, 18, 19, 0).AddDays($_); $kept = @(Select-Kept ($kept + ('daily-' + $at.ToString('yyyy-MM-dd-HHmmss') + '.db')) $at) }
ConvertTo-Json $kept"""))
    days = [first + timedelta(days=n) for n in range(541)]
    newest = {to_jalali(day)[:2]: day for day in days}  # the last one wins
    expected = {day for day in days if (days[-1] - day).days <= 28} | set(newest.values())
    assert {date.fromisoformat(name[6:16]) for name in found} == expected and len(newest) == 18


@windows
def test_windows_has_the_same_jalali_months_as_the_app(pc):
    found = json.loads(pc("""$day = [datetime]::new(2026, 3, 1, 23, 59, 59); $before = ''; $starts = @()
while ($day.Year -lt 2060) { $month = Get-JalaliMonth $day; if ($month -ne $before) { $starts += "$month $($day.ToString('yyyy-MM-dd'))"; $before = $month }; $day = $day.AddDays(1) }
ConvertTo-Json $starts"""))[1:]
    assert len(found) > 400
    for line in found:
        month, start = line.split()
        assert to_jalali(date.fromisoformat(start)) == (int(month[:4]), int(month[5:]), 1), line


@windows
@pytest.mark.parametrize("hours, failures, warned, expected", [(5, 9, "", False), (30, 0, "", True), (30, 1, "", False), (30, 3, "", True), (30, 3, "today", False)])
def test_when_it_warns(pc, hours, failures, warned, expected):
    day = "(Get-Date -Format 'yyyy-MM-dd')" if warned else "''"
    pc(f"Show-Warning @{{ failures = {failures}; warned = {day} }} ('daily-' + (Get-Date).AddHours(-{hours}).ToString('yyyy-MM-dd-HHmmss') + '.db')")
    log = pc.here / "log.txt"
    assert (log.exists() and "WARNING" in log.read_text(encoding="utf-8-sig")) == expected


@windows
def test_the_scheduled_task_catches_up_and_shows_no_window(pc):
    found = json.loads(pc("""$p = Get-TaskParts; @{ execute = $p.Action.Execute; arguments = $p.Action.Arguments; start = ([datetime]$p.Trigger[0].StartBoundary).ToString('HH:mm')
every = $p.Trigger[0].Repetition.Interval; logon = $p.Trigger[1].CimClass.CimClassName; catches_up = $p.Settings.StartWhenAvailable; only_on_power = $p.Settings.DisallowStartIfOnBatteries
only_online = $p.Settings.RunOnlyIfNetworkAvailable } | ConvertTo-Json"""))
    assert found["execute"].endswith("conhost.exe") and found["arguments"].startswith("--headless powershell.exe") and found["arguments"].endswith("-Quiet")
    assert (found["every"], found["start"], found["catches_up"], found["logon"]) == ("PT6H", "00:40", True, "MSFT_TaskLogonTrigger")
    assert not found["only_on_power"] and not found["only_online"]  # the script itself waits for the connection


@windows
def test_a_run_leaves_one_line_in_the_log_and_the_log_stays_short(tmp_path):
    """The script as a whole, on a PC that cannot reach its server (.invalid is never an address)."""
    folder = tmp_path / "copies"
    folder.mkdir()
    (folder / "log.txt").write_text("".join(f"2026-12-01 00:40:00 line {n}\n" for n in range(600)), encoding="utf-8-sig")
    script = tmp_path / "pull-backups.ps1"
    text = domain.stamp(SCRIPT.read_text(encoding="utf-8-sig"), domain.STAMPED["tools/pull_backups/pull-backups.ps1"], "panel.invalid")  # as with another setting
    script.write_text(text.replace("$IN_A_HURRY = 10, 30", "$IN_A_HURRY = 0, 0"), encoding="utf-8-sig")
    done = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Folder", str(folder), "-NoTask",
                           "-SshFolder", str(tmp_path / "ssh")], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    lines = (folder / "log.txt").read_text(encoding="utf-8-sig").splitlines()
    assert done.returncode == 1 and "NOT DONE" in lines[-1] and len(lines) < 460, done.stdout + done.stderr
    assert sum("did not work" in line for line in lines) == 2 and (folder / "program" / "pull-backups.ps1").is_file()  # installed all the same
    assert (tmp_path / "ssh" / "rebel_backup.pub").is_file() and "Log " in done.stdout
    assert "  HostName panel.invalid\n" in (folder / "program" / "ssh_config").read_text() and "asks" not in done.stdout  # nobody types the address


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
