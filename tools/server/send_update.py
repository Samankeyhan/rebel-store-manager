"""python -m tools.server.send_update [FILE] [--host rebel] [--trial]   (server-update.cmd)

Sends a release file to the server and starts the update there. Without FILE it takes the release of the version that `main` has here
now, and refuses when there is none, so an old file is never sent by mistake. `rebel` is the short name in the SSH settings of Windows
(docs/RUNNING-server.md, section 4). The update itself runs on the server and goes on when this window or the connection closes.
Exit codes: 0 done or up to date, 1 refused or rolled back, 2 could not be done or the connection broke."""

import argparse
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from db.connection import PROJECT_ROOT

NAME = re.compile(r"rebel-release-\d{4}-\d\d-\d\d-([0-9a-f]{8})\.tar")
HOST = re.compile(r"[A-Za-z0-9][\w.@-]*")
CONNECTION_LOST = 255  # ssh's own exit code


@dataclass
class Ctx:
    root: Path = PROJECT_ROOT
    say: Callable[[str], None] = print
    run: Callable = subprocess.run
    which: Callable = shutil.which


def newest_release(ctx: Ctx) -> Path | None:
    result = ctx.run(["git", "rev-parse", "refs/heads/main"], cwd=str(ctx.root), capture_output=True, text=True)
    commit = (result.stdout or "").strip()[:8]
    found = sorted((ctx.root / "dist").glob(f"rebel-release-*-{commit}.tar")) if len(commit) == 8 else []
    return found[-1] if found else None


def send(ctx: Ctx, file: Path | None, host: str, trial: bool) -> int:
    if not HOST.fullmatch(host):
        ctx.say(f"REFUSED: {host} is not the name of a server.")
        return 1
    file = file or newest_release(ctx)
    if file is None:
        ctx.say("REFUSED: there is no release file of the version that main has here. Double-click make-release.cmd first.")
        return 1
    if not file.is_file() or not NAME.fullmatch(file.name):
        ctx.say(f"REFUSED: {file} is not a release file (rebel-release-<date>-<version>.tar).")
        return 1
    if ctx.which("scp") is None or ctx.which("ssh") is None:
        ctx.say("FAILED: Windows has no SSH. Settings > System > Optional features > OpenSSH Client.")
        return 2
    ctx.say(f"Release  : {file.name}  ({file.stat().st_size / 1e6:.1f} MB)\nServer   : {host}\n")
    ctx.say("Sending the file (it may ask for the passphrase of your key) ...")
    # A relative path: scp would read the C: of a Windows path as the name of a server.
    if ctx.run([ctx.which("scp"), file.name, f"{host}:{file.name}"], cwd=str(file.parent)).returncode != 0:
        ctx.say("FAILED: the file did not reach the server. Nothing was changed there. Check the internet and run this again.")
        return 2
    ctx.say("\nStarting the update on the server ...")
    code = ctx.run([ctx.which("ssh"), "-t", host, f"sudo rebel-update {'--trial ' if trial else ''}{file.name}"]).returncode
    if code == CONNECTION_LOST:
        ctx.say(f"The connection broke. An update that had started goes on by itself. See it with:\n  ssh -t {host} sudo rebel-update --show")
        return 2
    return code


def main(argv: list[str] | None = None, ctx: Ctx | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.server.send_update", description="Send a release to the server and update it.")
    parser.add_argument("file", nargs="?", type=Path, help="the release file (default: the one of main, in dist)")
    parser.add_argument("--host", default="rebel", help="the server's short name in the SSH settings (default: rebel)")
    parser.add_argument("--trial", action="store_true", help="the release was made from another branch, on purpose")
    args = parser.parse_args(argv)
    return send(ctx or Ctx(), args.file.resolve() if args.file else None, args.host, args.trial)


if __name__ == "__main__":
    sys.exit(main())
