"""Everything that names the shop is in one place, frontend/branding/ (its README says what each file is). The app may be
set up for another shop by swapping that folder, so a name typed anywhere else is a mistake this test reports."""

import json
import re
import struct
import unicodedata

import pytest

from config import store_info
from db.connection import PROJECT_ROOT

BRANDING = PROJECT_ROOT / "frontend" / "branding"
BRAND = json.loads((BRANDING / "brand.json").read_text(encoding="utf-8"))
# Not the migrations: 001 names the shop in a comment, and a migration is never edited.
CODE = {
    "api": ("*.py",), "config": ("*.py",), "db": ("*.py",), "pdf": ("*.py",), "tools": ("*.py",),
    "frontend/app": ("*.ts", "*.tsx", "*.css"), "frontend/components": ("*.ts", "*.tsx"),
    "frontend/lib": ("*.ts", "*.tsx"), "frontend/scripts": ("*.mjs",),
}


def _plain(text: str) -> str:
    """Without the vowel marks: «رِبل» and «ربل» are one name."""
    return "".join(c for c in unicodedata.normalize("NFC", text) if not unicodedata.combining(c))


def _names() -> list[str]:
    values = [BRAND[k] for k in ("appName", "appNameShort", "appNameEnglish", "shopName", "address", "phone")]
    return [_plain(v) for v in values if v]


# "Rebel" as a word; the internal names stay: REBEL_DB, rebel.app (log names), start-rebel.cmd, rebel.displayCurrency.
WORD = re.compile(rf"(?<![\w-]){re.escape(BRAND['appNameEnglish'].split()[0])}(?![\w-])")


def _named_in(text: str) -> list[tuple[int, str]]:
    found = []
    for number, line in enumerate(_plain(text).splitlines(), 1):
        if any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", line) for name in _names()) or WORD.search(line):
            found.append((number, line.strip()[:120]))
    return found


def test_the_shop_is_named_only_in_the_branding_folder():
    files = [p for folder, patterns in CODE.items() for pattern in patterns for p in (PROJECT_ROOT / folder).rglob(pattern)]
    files += list(PROJECT_ROOT.glob("*.cmd"))
    assert len(files) > 300  # the walk really finds the code
    found = [f"{p.relative_to(PROJECT_ROOT)}:{n}  {line}" for p in files for n, line in _named_in(p.read_text(encoding="utf-8"))]
    assert not found, "the shop is named outside frontend/branding/:\n" + "\n".join(found)


@pytest.mark.parametrize("line", [f"title: '{BRAND['appName']}'", f"به {BRAND['shopName']} خوش آمدید", f'"{BRAND["appNameEnglish"]} API"'])
def test_the_search_finds_a_name(line):
    assert _named_in(line)


@pytest.mark.parametrize("line", ['log = getLogger("rebel.app")', "set REBEL_DB=x", "start-rebel.cmd", '"rebel.displayCurrency"'])
def test_internal_names_are_not_the_shop(line):
    assert not _named_in(line)


def test_no_colour_outside_the_theme():
    css = (PROJECT_ROOT / "frontend" / "app" / "globals.css").read_text(encoding="utf-8")
    assert "../branding/theme.css" in css
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b|oklch\(", css)


def _tokens(theme: str, selector: str) -> set[str]:
    return set(re.findall(r"^\s*(--[\w-]+):", re.search(rf"{re.escape(selector)} \{{(.*?)\n\}}", theme, re.S).group(1), re.M))


def test_both_themes_name_every_colour():
    theme = (BRANDING / "theme.css").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert _tokens(theme, ":root") - _tokens(theme, ".dark") <= {"--radius", "--brand-red", "--navy"}
    assert not _tokens(theme, ".dark") - _tokens(theme, ":root")


def test_python_reads_the_same_file():
    assert (store_info.STORE_NAME, store_info.STORE_ADDRESS, store_info.STORE_PHONE) == (BRAND["shopName"], BRAND["address"], BRAND["phone"])
    assert store_info.APP_TITLE == BRAND["appNameEnglish"] and store_info.APP_TITLE.isascii()
    assert (PROJECT_ROOT / store_info.LOGO_PATH).is_file()


@pytest.mark.parametrize(
    "name, size", [("icon-192.png", 192), ("icon-512.png", 512), ("icon-maskable-512.png", 512), ("apple-icon-180.png", 180)]
)
def test_the_icons_have_the_size_the_manifest_says(name, size):
    head = (BRANDING / name).read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", head[16:24]) == (size, size)


def test_the_browser_colours_are_hex():
    assert all(re.fullmatch(r"#[0-9A-Fa-f]{6}", BRAND[k]) for k in ("themeColor", "backgroundColor"))
