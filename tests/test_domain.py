"""The address of the panel is one setting, `panelDomain` in frontend/branding/brand.json (tools/server/domain.py). Another address there must
reach every file that is made from it: the stamped ones here, the release and what setup.sh writes on the server, and the certificates' names
(those need bash and openssl, so they run on Ubuntu; tests/test_server_kit.py has the emergency certificate and the release)."""

import json
import re
import shutil
import subprocess
import sys

import pytest

from db.connection import PROJECT_ROOT
from tools.server import domain

HERE = domain.read()
OTHER = "kiosk.example.test"
SETUP = (PROJECT_ROOT / "server" / "setup.sh").read_text(encoding="utf-8")
NGINX = (PROJECT_ROOT / "server" / "files" / "nginx-site.conf").read_text(encoding="utf-8")
linux = pytest.mark.skipif(sys.platform != "linux", reason="needs bash and openssl")


@pytest.fixture
def root(tmp_path):
    for name in (domain.SETTING, *domain.STAMPED):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(PROJECT_ROOT / name, tmp_path / name)
    return tmp_path


def test_the_files_have_the_address_of_the_setting():
    assert domain.out_of_step() == [], "run: python -m tools.server.domain"


def test_the_address_is_typed_nowhere_else():
    folders = ("api", "config", "db", "docs", "frontend/app", "frontend/components", "frontend/lib", "frontend/scripts", "migrations", "pdf", "server", "tests", "tools")
    files = [p for f in folders for p in (PROJECT_ROOT / f).rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    files += [p for p in PROJECT_ROOT.iterdir() if p.is_file() and p.suffix in (".cmd", ".md", ".txt", ".ini", ".toml")]
    assert len(files) > 400
    found = {p.relative_to(PROJECT_ROOT).as_posix() for p in files if HERE.encode() in p.read_bytes()}
    assert found == set(domain.STAMPED)


def test_another_address_reaches_every_file_and_only_the_address_changes(root):
    before = {name: (root / name).read_bytes() for name in (domain.SETTING, *domain.STAMPED)}
    assert domain.write(root, OTHER) == [domain.SETTING, *domain.STAMPED]
    assert domain.read(root) == OTHER and domain.out_of_step(root) == []
    for name, old in before.items():
        assert (root / name).read_bytes() == old.replace(HERE.encode(), OTHER.encode()) != old
    guide = (root / "docs" / "RUNNING-server.md").read_text(encoding="utf-8")
    assert f"nslookup {OTHER}\n" in guide and f"nslookup www.{OTHER}\n" in guide and guide.count(OTHER) > 15
    assert f"https://{OTHER}" in guide[guide.index("## 19."):]  # the Persian page
    assert domain.write(root) == []
    domain.write(root, HERE)
    assert {name: (root / name).read_bytes() for name in before} == before


def test_a_setting_changed_by_hand_is_noticed_and_written(root):
    path = root / domain.SETTING
    path.write_text(path.read_text(encoding="utf-8").replace(HERE, OTHER), encoding="utf-8")
    assert domain.out_of_step(root) == list(domain.STAMPED)
    assert domain.main([], root) == 0 and domain.out_of_step(root) == []


@pytest.mark.parametrize("name", ["https://example.test", "www.example.test", "Example.test", "example", "a b.test", "example.test/x", "-h.example.test; rm"])
def test_only_a_plain_name_is_accepted(root, name):
    before = (root / domain.SETTING).read_bytes()
    assert domain.main([name], root) == 1 and (root / domain.SETTING).read_bytes() == before


def test_the_guide_has_the_dns_steps_for_both_names():
    guide = (PROJECT_ROOT / "docs" / "RUNNING-server.md").read_text(encoding="utf-8")
    section = guide[guide.index("## 5. "):guide.index("## 6. ")]
    assert "ArvanCloud" in section and "| A | `@` |" in section and "| A | `www` |" in section and section.count("**off**") == 2
    # The address from before had its DNS at Sazito; now only the web shop's orders come from there (section 20).
    assert "sazito" not in section.lower() and "--domain" not in guide
    assert not [line for line in guide.splitlines() if "sazito" in line.lower() and re.search(r"\bDNS\b|\brecords?\b", line)]


# ---------------------------------------------------------------- the server


def test_nginx_answers_to_both_names_and_www_leads_to_the_one_address():
    site = NGINX.replace("@DOMAIN@", OTHER)
    plain, app, www = [block for block in re.findall(r"^server \{\n.*?^\}", site, re.M | re.S) if OTHER in block]
    assert "listen 80;" in plain and f"server_name {OTHER} www.{OTHER};" in plain and f"return 301 https://{OTHER}$request_uri;" in plain
    assert f"server_name {OTHER};" in app and "proxy_pass" in app and "return" not in app
    assert f"server_name www.{OTHER};" in www and "listen 443 ssl" in www and f"return 301 https://{OTHER}$request_uri;" in www and "proxy_pass" not in www


def test_the_server_takes_the_address_from_the_release_only():
    assert '"domain"' in SETUP and "--domain)" not in SETUP
    assert '-d "$DOMAIN" -d "$WWW"' in SETUP and "WWW=www.$DOMAIN" in SETUP  # Let's Encrypt
    assert "REBEL_PUBLIC_URL=https://$DOMAIN" in SETUP and "$'DOMAIN='\"$DOMAIN\"" in SETUP


@linux
def test_setup_reads_the_release_and_makes_a_certificate_for_both_names(tmp_path):
    """The lines of setup.sh themselves, with its folders in a temporary one."""
    (tmp_path / "manifest.json").write_text(json.dumps({"commit": "0" * 40, "domain": OTHER}, indent=2) + "\n")
    (tmp_path / "tls").mkdir()
    reading = "\n".join(re.findall(r"^(?:DOMAIN|WWW)=.*$", SETUP, re.M))
    making = re.search(r"^# covers FILE.*?^fi$", SETUP, re.M | re.S).group(0)

    def run(more: str = "") -> str:
        script = f"set -euo pipefail\nHERE={tmp_path}; TLS={tmp_path}/tls\nchanged() {{ echo changed; }}\n{reading}\n{making}\n{more}"
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout

    assert run('echo "$DOMAIN $WWW"') == f"changed\n{OTHER} www.{OTHER}\n"
    assert run() == ""  # a second run leaves it alone
    names = subprocess.run(["openssl", "x509", "-in", str(tmp_path / "tls/placeholder/fullchain.pem"), "-noout", "-ext", "subjectAltName"],
                           capture_output=True, text=True, check=True).stdout
    assert re.findall(r"DNS:([\w.-]+)", names) == [OTHER, f"www.{OTHER}"]
    assert run("covers $TLS/placeholder/fullchain.pem shop.example.test || echo no") == "no\n"
    (tmp_path / "manifest.json").write_text(json.dumps({"domain": "new.example.test"}, indent=2))
    assert run('covers $TLS/placeholder/fullchain.pem "$DOMAIN" "$WWW" && echo both') == "changed\nboth\n"  # the address changed: a new one


def test_preflight_asks_for_both_names():
    text = (PROJECT_ROOT / "server" / "preflight.sh").read_text(encoding="utf-8")
    assert 'for name in "$DOMAIN" "www.$DOMAIN"' in text and "manifest.json" in text
