"""The server kit: the release file (tools/server/make_release.py) is made for real from a small git repository, with the npm build and the
download of the packages faked; the server's settings are read as text. The scripts themselves run only on a real Ubuntu:
docs/RUNNING-server.md says how they are used, and the report of each part says how they were tried."""

import hashlib
import json
import re
import subprocess
import sys
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from db.connection import PROJECT_ROOT
from tools.server import domain
from tools.server import make_release as mr
from tools.update_app.errors import CannotRun, Refused

SERVER = PROJECT_ROOT / "server"
GUIDE = (PROJECT_ROOT / "docs" / "RUNNING-server.md").read_text(encoding="utf-8")
ONLY_FOR_TESTS = {"pytest", "pdfplumber", "httpx"}


def _plain(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _text(name: str) -> str:
    return (SERVER / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- what the server installs


def test_the_lock_has_every_package_the_app_needs():
    wanted = {_plain(re.split(r"[\[=<>~ ]", line)[0]) for line in (PROJECT_ROOT / "requirements.txt").read_text().split("\n") if line.strip()}
    lines = [line for line in _text("requirements.lock").splitlines() if not line.startswith("#")]
    for line in lines:
        assert re.fullmatch(r"[\w.-]+==[\w.]+ --hash=sha256:[0-9a-f]{64}", line), line
    locked = {_plain(line.split("==")[0]) for line in lines}
    assert ONLY_FOR_TESTS <= wanted
    assert wanted - ONLY_FOR_TESTS <= locked, "a package is missing in server/requirements.lock (docs/RUNNING-server.md, last section)"
    assert "uvloop" in locked and "colorama" not in locked  # resolved for Linux, not for Windows


def test_the_app_does_not_use_a_package_that_only_tests_have():
    pattern = re.compile(rf"^\s*(?:import|from)\s+({'|'.join(ONLY_FOR_TESTS)})\b", re.M)
    for folder in ("api", "config", "db", "pdf", "tools"):
        for path in (PROJECT_ROOT / folder).rglob("*.py"):
            assert not pattern.search(path.read_text(encoding="utf-8")), path


def test_the_server_files_keep_linux_line_endings():
    assert re.search(r"^server/\*\* text eol=lf$", (PROJECT_ROOT / ".gitattributes").read_text(), re.M)
    for path in (p for p in SERVER.rglob("*") if p.is_file()):
        assert b"\r" not in path.read_bytes(), path


@pytest.mark.skipif(sys.platform != "linux", reason="needs bash")
@pytest.mark.parametrize("name", [*mr.SCRIPTS, *(f"files/rebel-{n}" for n in ("users", "update", "may-start", "backup", "restore", "close", "certificate", "status"))])
def test_the_scripts_are_valid_bash(name):
    assert subprocess.run(["bash", "-n", str(SERVER / name)], capture_output=True).returncode == 0


def test_nginx_logs_no_query_string_and_passes_the_real_address():
    site = _text("files/nginx-site.conf")
    log_format = re.search(r"^log_format rebel '(.*)';$", site, re.M).group(1)
    assert "$uri" in log_format and not re.search(r"\$(request|request_uri|args|query_string|http_\w+)\b", log_format)
    assert set(re.findall(r"access_log\s+(.*?);", site)) == {"/var/log/nginx/rebel-access.log rebel", "off"}
    assert set(re.findall(r"error_log\s+(.*?);", site)) == {"/var/log/nginx/rebel-error.log crit"}
    assert re.findall(r"X-Forwarded-For\s+(\S+);", site) == ["$remote_addr"]
    assert set(re.findall(r"proxy_pass (\S+);", site)) == {"http://127.0.0.1:8000"}
    assert set(re.findall(r"@\w+@", site)) == set(re.findall(r"@\w+@", _text("setup.sh"))) == {"@DOMAIN@", "@HSTS@"}


def test_the_service_listens_inside_only_and_writes_only_its_data():
    unit = _text("files/rebel.service")
    assert "--host 127.0.0.1 --port 8000 --no-access-log" in unit and "--workers" not in unit
    assert re.findall(r"^ReadWritePaths=(.*)$", unit, re.M) == ["/srv/rebel/app/data"]
    assert "ProtectSystem=strict" in unit and "User=rebel" in unit and "Restart=on-failure" in unit


def test_the_key_of_the_web_shop_stays_in_one_root_only_file():
    """systemd hands it over; the environment, the settings of the service, the backups and the releases never hold it."""
    unit = _text("files/rebel.service")
    assert re.findall(r"^(?:Load|Set)Credential=.*$", unit, re.M) == [
        "LoadCredential=sazito.conf:/etc/rebel/sazito.conf", "SetCredential=sazito.conf:#not-connected"]  # the second: or it would not start
    assert re.search(r"^RuntimeDirectory=rebel$", unit, re.M) and re.search(r"^RuntimeDirectoryMode=0755$", unit, re.M)
    command = _text("files/rebel-sazito")
    assert 'touch(mode=0o600)' in command and "getpass.getpass" in command and "X-API-Key" not in command
    for name in ("files/rebel-backup", "files/rebel-restore", "files/rebel-update", "rebuild.sh", "activate.sh"):
        assert "sazito" not in _text(name), name
    assert re.findall(r".*sazito\.conf.*", _text("setup.sh")) == ['[ -f $CONF/sazito.conf ] || say " - The web shop is not connected: sudo rebel-sazito --setup"']


def test_the_webhook_has_its_own_door():
    from api.auth import TOKEN_ONLY

    [(_, path)] = TOKEN_ONLY
    door = re.search(rf"location = /api{re.escape(path)} \{{(.*?)\n    \}}", _text("files/nginx-site.conf"), re.S).group(1)
    assert "limit_except POST { deny all; }" in door and "limit_req zone=hooks" in door and "proxy_pass http://127.0.0.1:8000;" in door
    assert "proxy_set_header" not in door  # or it would lose the real address and the host


def test_every_file_of_the_kit_is_installed_by_setup():
    setup = _text("setup.sh")
    loops = " ".join(re.findall(r"^for f in (.*?); do$", setup, re.M)).split()
    for path in (SERVER / "files").iterdir():
        assert path.name in loops or f"files/{path.name}" in setup, path.name


def test_the_key_of_the_backups_can_only_read_them():
    lines = [line.strip() for line in _text("files/sshd-rebel-pull.conf").splitlines() if not line.startswith("#")]
    assert lines[0] == "Match User rebel-pull,rebel-pulled"
    assert {"ChrootDirectory /srv/rebel-backups", "ForceCommand internal-sftp -R", "DisableForwarding yes", "PermitTTY no", "PasswordAuthentication no"} <= set(lines)
    setup = _text("setup.sh")
    assert "put_dir /srv/rebel-backups 755 root:root" in setup  # sshd refuses a folder that anybody else can change
    assert "forcecommand internal-sftp -R" in setup  # setup asks sshd whether it really counts


def test_the_watcher_has_no_powers_and_the_backup_runs_every_six_hours():
    unit = _text("files/rebel-watch.service")
    assert re.search(r"^CapabilityBoundingSet=$", unit, re.M) and "ProtectSystem=strict" in unit and "ProtectHome=yes" in unit
    assert "OnCalendar=*-*-* 00,06,12,18:20:00" in _text("files/rebel-backup.timer") and "Persistent=yes" in _text("files/rebel-backup.timer")
    assert "OnUnitActiveSec=5min" in _text("files/rebel-watch.timer")


def test_a_failure_in_the_rebuild_files_stops_there():
    """bash forgets "set -e" in "f || ...": then a release that did not fit on the disk got a checksum and looked whole."""
    assert "(set -e; rebuild_set); rebuilt=$?" in _text("files/rebel-backup")


def test_the_words_of_an_update_reach_the_watcher():
    update, watch = _text("files/rebel-update"), _text("files/rebel-watch")
    used = set(re.findall(r"\balert ([a-z-]+)", update))
    known = re.search(r"^EVENTS = \{(.*?)^\}", watch, re.M | re.S).group(1)
    assert used == set(re.findall(r'^    "([a-z-]+)":', known, re.M))
    from tools.update_app import rollback

    source = Path(rollback.__file__).read_text(encoding="utf-8")
    assert "THE ROLLBACK FAILED" in source and "Rolled back to" in source  # what rebel-update looks for


@pytest.mark.skipif(sys.platform != "linux", reason="needs openssl and bash")
def test_the_trust_file_vouches_for_one_address_and_stays_the_same(tmp_path):
    """rebel-certificate with its folders moved into a temporary one: nginx and root are not needed for making the files."""
    (tmp_path / "tls").mkdir()
    (tmp_path / "setup.conf").write_text("DOMAIN=panel.example.test\n")
    script = _text("files/rebel-certificate").replace("/etc/rebel", str(tmp_path)).replace('[ "$(id -u)" = 0 ] ||', "true ||")
    script = script.split('case ${1:-} in\n    "") show')[0]

    def run(commands: str) -> str:
        return subprocess.run(["bash", "-c", script + commands], capture_output=True, text=True, check=True).stdout

    assert run("prepare") == "new\n"
    trust = (tmp_path / "emergency.crt").read_bytes()
    assert run("prepare; make_certificate") == "" and (tmp_path / "emergency.crt").read_bytes() == trust  # it is on everybody's phone
    made = tmp_path / "tls" / "emergency.new" / "one.pem"
    sign = """for n in panel.example.test www.panel.example.test shop.example.test example.test; do
        openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -subj /CN=x -keyout $TLS/k -out $TLS/c 2>/dev/null
        openssl x509 -req -in $TLS/c -CA $CA/ca.crt -CAkey $CA/ca.key -set_serial 5 -days 9 -out $TLS/o -extfile <(echo "subjectAltName=DNS:$n") 2>/dev/null
        openssl verify -CAfile $TRUST $TLS/o >/dev/null 2>&1 && echo "$n"; done; true"""
    assert run(sign) == "panel.example.test\nwww.panel.example.test\n"
    text = subprocess.run(["openssl", "x509", "-in", str(made), "-noout", "-text"], capture_output=True, text=True, check=True).stdout
    for crt in (made, tmp_path / "emergency.crt"):  # a device whose clock is behind the server's must accept both
        start = subprocess.run(["openssl", "x509", "-in", str(crt), "-noout", "-startdate"], capture_output=True, text=True, check=True).stdout
        begins = datetime.strptime(start.strip(), "notBefore=%b %d %H:%M:%S %Y GMT")
        assert datetime.now(timezone.utc).replace(tzinfo=None) - begins > timedelta(hours=23)
    assert "DNS:panel.example.test, DNS:www.panel.example.test\n" in text and "TLS Web Server Authentication" in text and "CA:FALSE" in text
    assert {oct(p.stat().st_mode)[-3:] for p in (tmp_path / "emergency").iterdir()} == {"600"}
    (tmp_path / "setup.conf").write_text("DOMAIN=other.example.test\n")
    assert run("prepare") == "new\n"


def test_the_certificate_of_an_emergency_survives_setup_and_a_rebuild():
    setup, backup, rebuild = _text("setup.sh"), _text("files/rebel-backup"), _text("rebuild.sh")
    assert '[ "$(readlink $TLS/current)" = $TLS/placeholder ]; then' in setup  # only the first one is replaced by itself
    assert "parts+=(etc/rebel/emergency)" in backup and "etc/(letsencrypt|rebel/emergency)/" in rebuild
    days = int(re.search(r"^DAYS=(\d+)", _text("files/rebel-certificate"), re.M).group(1))
    assert 365 <= days <= 825  # phones of Apple refuse a longer one


def test_ssh_allows_keys_only():
    script = _text("harden-ssh.sh")
    for setting in ("PermitRootLogin no", "PasswordAuthentication no", "KbdInteractiveAuthentication no", "AuthenticationMethods publickey"):
        assert re.search(rf"^{setting}$", script, re.M), setting
        assert f'"{setting.lower()}"' in script, f"{setting} is not checked after it is set"
    assert "/etc/ssh/sshd_config.d/00-" in script


# ---------------------------------------------------------------- the release file


def git(cwd: Path, *args: str) -> str:
    settings = ["-c", "user.name=t", "-c", "user.email=t@example.test", "-c", "core.autocrlf=true", "-c", "init.defaultBranch=main"]
    return subprocess.run(["git", *settings, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def ctx(tmp_path):
    root = tmp_path / "repo"
    (root / "server" / "files").mkdir(parents=True)
    (root / "frontend" / "branding").mkdir(parents=True)
    (root / domain.SETTING).write_text('{"panelDomain": "kiosk.example.test"}')
    (root / "migrations").mkdir()
    for name in mr.SCRIPTS:
        (root / "server" / name).write_bytes(b"#!/bin/bash\necho " + name.encode() + b"\n")
    (root / "server" / "files" / "rebel.service").write_bytes(b"[Service]\n")
    (root / "server" / "requirements.lock").write_bytes(b"# two packages\none==1.0 --hash=sha256:00\ntwo==2.0 --hash=sha256:00\n")
    (root / "frontend" / "package-lock.json").write_text("{}")
    (root / "migrations" / "001_a.sql").write_text("-- a")
    (root / "migrations" / "022_b.sql").write_text("-- b")
    (root / ".gitignore").write_text("node_modules/\nout/\n")
    (root / ".gitattributes").write_text("server/** text eol=lf\n")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first")
    git(tmp_path, "clone", "-q", "--bare", str(root), "github.git")
    git(root, "remote", "add", "origin", str(tmp_path / "github.git"))
    git(root, "fetch", "-q", "origin")
    context = mr.Ctx(root=root, out=tmp_path / "dist", python="py")
    context.lines, context.built, context.downloads = [], [], []
    context.say = context.lines.append

    def build(work, out_dir, log, head, env):
        context.built.append((work, head, env["npm_config_prefer_offline"]))
        assert not out_dir.exists()  # nothing of an older build is left
        (work / "frontend" / "node_modules").mkdir(exist_ok=True)
        (out_dir / "orders").mkdir(parents=True)
        (out_dir / "index.html").write_text("page")
        (out_dir / "orders" / "index.html").write_text("orders")
        (out_dir / ".rebel-build.json").write_text(json.dumps({"api": "/api", "git": head}))

    def run(args, **kwargs):
        if args[0] == "py":
            context.downloads.append(args)
            folder = Path(args[args.index("--dest") + 1])
            folder.mkdir(parents=True)
            for name in ("one-1.0-py3-none-any.whl", "two-2.0-py3-none-any.whl"):
                (folder / name).write_bytes(name.encode())
            return subprocess.CompletedProcess(args, 0, b"", b"")
        return subprocess.run(args, **kwargs)

    context.build, context.run = build, run
    return context


def unpack(path: Path) -> dict[str, tuple[bytes, int]]:
    with tarfile.open(path) as tar:
        found = {m.name: (tar.extractfile(m).read(), m.mode) for m in tar.getmembers()}
    (folder,) = {name.split("/")[0] for name in found}
    assert folder == path.stem
    return {name.removeprefix(folder + "/"): value for name, value in found.items()}


def test_a_release_holds_one_commit_with_right_checksums(ctx, tmp_path):
    (ctx.root / "server" / "setup.sh").write_text("half-finished work in the folder")
    (ctx.root / "secret.txt").write_text("not committed")
    before = git(ctx.root, "status", "--porcelain")
    path = mr.make(ctx)
    commit = git(ctx.root, "rev-parse", "HEAD")
    assert re.fullmatch(rf"rebel-release-\d{{4}}-\d\d-\d\d-{commit[:8]}\.tar", path.name)
    files = unpack(path)
    assert set(files) == {"SHA256SUMS", "manifest.json", "repo.bundle", "screens.tar.gz", "requirements.lock", "files/rebel.service",
                          "wheels/one-1.0-py3-none-any.whl", "wheels/two-2.0-py3-none-any.whl", *mr.SCRIPTS}
    sums = dict(reversed(line.split("  ")) for line in files["SHA256SUMS"][0].decode().splitlines())
    assert sums == {name: hashlib.sha256(data).hexdigest() for name, (data, _) in files.items() if name != "SHA256SUMS"}
    assert files["setup.sh"] == (b"#!/bin/bash\necho setup.sh\n", 0o755)  # the committed one, able to run, Linux line endings
    manifest = json.loads(files["manifest.json"][0])
    assert (manifest["commit"], manifest["branch"], manifest["schema"], manifest["domain"]) == (commit, "main", 22, "kiosk.example.test")
    # setup.sh finds the commit with this pattern
    assert re.search(r'^ *"commit": "([0-9a-f]{40})"', files["manifest.json"][0].decode(), re.M).group(1) == commit

    (tmp_path / "b").write_bytes(files["repo.bundle"][0])
    git(tmp_path, "clone", "-q", "--branch", "main", "b", "server-copy")
    assert git(tmp_path / "server-copy", "rev-parse", "HEAD") == commit
    (tmp_path / "s.tgz").write_bytes(files["screens.tar.gz"][0])
    with tarfile.open(tmp_path / "s.tgz") as screens:
        assert set(screens.getnames()) == {".rebel-build.json", "index.html", "orders/index.html"}

    assert git(ctx.root, "status", "--porcelain") == before and not (ctx.root / "frontend" / "out").exists()
    assert ctx.built == [(ctx.work, commit, "true")]


def test_a_file_with_another_address_than_the_setting_is_refused(ctx):
    (ctx.root / "start-rebel.cmd").write_text("echo   Work on the server, in the browser: https://old.example.test\n")
    git(ctx.root, "add", "-A")
    git(ctx.root, "commit", "-qm", "old address")
    git(ctx.root, "branch", "b")
    with pytest.raises(Refused, match="start-rebel.cmd: another address than kiosk.example.test"):
        mr.make(ctx, "b")
    (ctx.root / domain.SETTING).write_text("{}")
    git(ctx.root, "commit", "-qam", "no address")
    git(ctx.root, "branch", "c")
    with pytest.raises(Refused, match="brand.json"):
        mr.make(ctx, "c")


def test_the_packages_are_asked_for_linux_with_their_checksums_and_only_once(ctx):
    mr.make(ctx)
    mr.make(ctx)
    ((args),) = ctx.downloads
    for needed in ("--require-hashes", "--no-deps", "--only-binary=:all:", "manylinux2014_x86_64"):
        assert needed in args
    assert args[args.index("--python-version") + 1] == "3.12"


def test_the_next_release_has_the_new_commit_and_nothing_of_the_old(ctx):
    mr.make(ctx)
    git(ctx.root, "rm", "-q", "migrations/022_b.sql")
    git(ctx.root, "commit", "-qm", "second")
    git(ctx.root, "push", "-q", "origin", "main")
    files = unpack(mr.make(ctx))
    manifest = json.loads(files["manifest.json"][0])
    assert manifest["commit"] == git(ctx.root, "rev-parse", "HEAD") and manifest["schema"] == 1


def test_main_that_is_not_on_github_is_refused_and_a_branch_is_marked(ctx):
    (ctx.root / "new.txt").write_text("x")
    git(ctx.root, "add", "new.txt")
    git(ctx.root, "commit", "-qm", "not pushed")
    with pytest.raises(Refused, match="not the same as main on GitHub"):
        mr.make(ctx)
    assert not ctx.built
    git(ctx.root, "branch", "feature/x")
    files = unpack(mr.make(ctx, "feature/x"))
    assert json.loads(files["manifest.json"][0])["branch"] == "feature/x" and "trial release" in "".join(ctx.lines)


def test_without_internet_the_last_fetch_counts(ctx):
    git(ctx.root, "remote", "set-url", "origin", str(ctx.root / "nowhere"))
    assert mr.make(ctx).is_file()
    assert any("GitHub was not reached" in line for line in ctx.lines)


def test_windows_line_endings_in_a_script_are_refused(ctx):
    (ctx.root / ".gitattributes").write_text("server/** -text\n")
    (ctx.root / "server" / "setup.sh").write_bytes(b"#!/bin/bash\r\n")
    git(ctx.root, "add", "-A")
    git(ctx.root, "commit", "-qm", "crlf")
    git(ctx.root, "branch", "b")
    with pytest.raises(Refused, match="setup.sh was committed with Windows line endings"):
        mr.make(ctx, "b")


def test_a_failed_build_or_download_leaves_no_release(ctx, capsys):
    def broken(*args, **kwargs):
        raise mr.frontend.BuildError("npm said no")

    ctx.build = broken
    assert mr.main([], ctx) == 2
    assert "npm said no" in "".join(ctx.lines) and not list(ctx.out.glob("rebel-release-*"))
    ctx.run = lambda args, **k: subprocess.CompletedProcess(args, 1, b"", b"no net") if args[0] == "py" else subprocess.run(args, **k)
    mr.shutil.rmtree(ctx.out / "wheels")
    with pytest.raises(CannotRun, match="no net"):
        mr.make(ctx)


# ---------------------------------------------------------------- the guide


def test_the_guide_names_real_files_options_and_places():
    assert (PROJECT_ROOT / "make-release.cmd").is_file()
    launcher = (PROJECT_ROOT / "make-release.cmd").read_bytes()
    assert b"-m tools.server.make_release %*" in launcher and b"\n" not in launcher.replace(b"\r\n", b"")
    for script, words in (("setup.sh", r"--[a-z]+"), ("harden-ssh.sh", r"(?:add-key|remove-key|list|lock|undo)\b")):
        text = _text(script)
        for word in set(re.findall(rf"{re.escape(script)} ({words})", GUIDE)):
            assert re.search(rf"^\s*{re.escape(word)}\)", text, re.M), f"{script} {word}"
    command = _text("files/rebel-update")
    for option in set(re.findall(r"rebel-update (--[a-z-]+)", GUIDE)):
        assert re.search(rf"^\s*{option}\)", command, re.M) and f"rebel-update {option}" in command.split("set -e")[0] or option == "--trial", option
    for name in ("rebel-restore", "rebel-watch", "rebel-status", "rebel-close", "rebel-certificate", "rebel-sazito"):
        for option in set(re.findall(rf"{name} (--[a-z-]+)", GUIDE)):
            assert option in _text(f"files/{name}"), f"{name} {option}"
    for word in set(re.findall(r"rebel-ssh ([a-z-]+)", GUIDE)):
        assert re.search(rf"^\s*{word}\)", _text("harden-ssh.sh"), re.M), word
    for launcher in ("move-to-server.cmd", "back-to-laptop.cmd"):
        assert (PROJECT_ROOT / launcher).is_file() and launcher in GUIDE
        for option in set(re.findall(rf"{launcher}`? (--[a-z-]+)", GUIDE)):
            assert f'"{option}"' in (PROJECT_ROOT / "tools" / "server" / "move.py").read_text(encoding="utf-8"), option
    helper = (PROJECT_ROOT / "tools" / "old_laptop" / "close-old-laptop.cmd").read_text(encoding="utf-8")
    assert r"tools\old_laptop\close-old-laptop.cmd" in GUIDE and "docs\\RUNNING-server.md" in helper
    for option in set(re.findall(r"close-old-laptop\.cmd`? (--[a-z-]+)", GUIDE)):
        assert f"'{option}'" in helper, option
    pull = (PROJECT_ROOT / "tools" / "pull_backups" / "pull-backups.ps1").read_text(encoding="utf-8-sig")
    for option in set(re.findall(r"pull-backups\.cmd`? -([A-Z]\w+)", GUIDE)):
        assert f"${option}" in pull.split("$ErrorActionPreference")[0], option
    for place in ("/srv/rebel-backups/database", "data/backups/before-restore", "data/backups/pre-update"):
        assert place in GUIDE
    assert (PROJECT_ROOT / "server-update.cmd").is_file() and "server-update.cmd" in GUIDE
    for place in ("/srv/rebel/app", "/var/log/nginx/rebel-access.log"):
        assert place in GUIDE and any(place in _text(n) for n in ("files/rebel.service", "files/nginx-site.conf"))
    assert "mirror.arvancloud.ir/ubuntu" in GUIDE and "RENEW_DAYS=40" in _text("setup.sh")


def test_the_kit_holds_no_address_of_a_real_server():
    for path in [*SERVER.rglob("*"), PROJECT_ROOT / "docs" / "RUNNING-server.md"]:
        if path.is_file():
            found = set(re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", path.read_text(encoding="utf-8")))
            assert found <= {"127.0.0.1", "0.0.0.0", "203.0.113.1", "1.2.3.4"}, path
