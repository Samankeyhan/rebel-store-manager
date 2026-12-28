"""python -m tools.server.domain [NEW.ADDRESS]

The address of the panel is written once: `panelDomain` in frontend/branding/brand.json. The app does not need it on a laptop; a release carries
it to the server (manifest.json), where setup.sh puts it into everything there, always together with www.<address>.
A few files are read or carried around on their own and cannot look it up: the guide, the shop laptop's helper, the PCs' backup script and
start-rebel.cmd. This tool writes the address into them (STAMPED). With NEW.ADDRESS it changes the setting first. Commit what it changed.
`tests/test_domain.py` and make-release.cmd refuse when a file has another address than the setting. Exit codes: 0 done, 1 refused."""

import json
import re
import sys
from pathlib import Path

from db.connection import PROJECT_ROOT

SETTING = "frontend/branding/brand.json"
KEY = "panelDomain"
# In each file, the place that says which address it was written with; that name is replaced everywhere in the file.
STAMPED = {
    "docs/RUNNING-server.md": r"^<!-- The address (\S+) ",
    "tools/old_laptop/close-old-laptop.cmd": r"^\$DOMAIN = '([^']+)'",
    "tools/pull_backups/pull-backups.ps1": r"^\$DOMAIN = '([^']+)'",
    "start-rebel.cmd": r"^echo   Work on the server, in the browser: https://(\S+)",
}
NAME = re.compile(r"(?!www\.)([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}")  # setup.sh has the same rule


def checked(name: str) -> str:
    if not NAME.fullmatch(name):
        raise ValueError(f"The address is only the name, in small letters, without https:// and without www (got: {name}).")
    return name


def read(root: Path = PROJECT_ROOT) -> str:
    return checked(json.loads((root / SETTING).read_text(encoding="utf-8")).get(KEY, ""))


def stamped_with(text: str, pattern: str) -> str:
    found = re.search(pattern, text, re.M)
    if not found:
        raise ValueError(f"The place of the address was not found: {pattern}")
    return found.group(1)


def stamp(text: str, pattern: str, name: str) -> str:
    return re.sub(rf"(?<![\w-]){re.escape(stamped_with(text, pattern))}(?![\w-])", name, text)


def out_of_step(root: Path = PROJECT_ROOT) -> list[str]:
    """The files that have another address than the setting."""
    name = read(root)
    return [f for f, pattern in STAMPED.items() if (root / f).is_file() and stamped_with((root / f).read_bytes().decode("utf-8"), pattern) != name]


def write(root: Path = PROJECT_ROOT, new: str | None = None) -> list[str]:
    """Returns the files it changed. Line endings and the mark at the start of a file stay as they are."""
    changed = []
    if new and checked(new) != read(root):
        path = root / SETTING
        path.write_bytes(re.sub(rf'("{KEY}": ")[^"]*"', rf'\g<1>{new}"', path.read_bytes().decode("utf-8")).encode("utf-8"))
        changed.append(SETTING)
    for name in out_of_step(root):
        path = root / name
        path.write_bytes(stamp(path.read_bytes().decode("utf-8"), STAMPED[name], read(root)).encode("utf-8"))
        changed.append(name)
    return changed


def main(argv: list[str] | None = None, root: Path = PROJECT_ROOT) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) > 1 or any(a.startswith("-") for a in args):
        print(__doc__)
        return 0 if args in (["-h"], ["--help"]) else 1
    try:
        changed = write(root, *args)
        print(f"The address of the panel: https://{read(root)}")
    except ValueError as exc:
        print(f"REFUSED: {exc}")
        return 1
    print("\n".join(f"  changed  {name}" for name in changed) or "  Every file has it already.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
