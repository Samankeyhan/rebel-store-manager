"""python -m tools.server.make_release [--branch NAME] [--out DIR]   (make-release.cmd)

Makes the one file a server is installed and updated from: dist/rebel-release-<date>-<commit>.tar with the code (a git
bundle), the built screens, the Linux Python packages and the setup scripts, so the server needs no GitHub, PyPI or npm.
It releases a COMMIT, never the files lying in the folder: everything is built in its own clone, dist/work, so the app that
runs here and its frontend/out are not touched. `main` must be equal to origin/main; `--branch` is for trying a branch out.
Exit codes: 0 made, 1 refused, 2 a step could not be done."""

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from db.connection import PROJECT_ROOT
from tools.run_app import frontend
from tools.server import domain
from tools.update_app.errors import CannotRun, Refused
from tools.update_app.fsutil import sha256_file

SCRIPTS = ("setup.sh", "activate.sh", "harden-ssh.sh", "preflight.sh", "rebuild.sh")
LOCK = "requirements.lock"


@dataclass
class Ctx:
    """Everything the tool touches outside itself; tests pass fakes."""

    root: Path = PROJECT_ROOT
    out: Path = PROJECT_ROOT / "dist"
    say: Callable[[str], None] = print
    run: Callable = subprocess.run
    build: Callable = frontend.build
    env: dict = field(default_factory=lambda: dict(os.environ))
    python: str = sys.executable
    now: Callable[[], time.struct_time] = time.localtime

    @property
    def work(self) -> Path:
        return self.out / "work"

    def command(self, args: list[str], what: str, cwd: Path | None = None, timeout: int = 600) -> bytes:
        try:
            result = self.run(args, cwd=str(cwd or self.root), capture_output=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as exc:
            raise CannotRun(f"{what}: {type(exc).__name__}") from None
        if result.returncode != 0:
            raise CannotRun(f"{what}:\n{result.stderr.decode('utf-8', 'replace').strip()[-1500:]}")
        return result.stdout

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return self.command(["git", *args], f"git {args[0]} failed", cwd).decode("utf-8", "replace").strip()


def choose_commit(ctx: Ctx, branch: str) -> str:
    commit = ctx.git("rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}")
    if branch != "main":
        ctx.say(f"NOTE: this is a trial release of the branch '{branch}', not of main.")
        return commit
    try:
        ctx.git("fetch", "origin", "main")
    except CannotRun:
        ctx.say("NOTE: GitHub was not reached; comparing with what was fetched last.")
    if ctx.git("rev-parse", "refs/remotes/origin/main") != commit:
        raise Refused("main here is not the same as main on GitHub. Update this folder first (git pull), then make the release.")
    return commit


def checkout(ctx: Ctx, branch: str, commit: str) -> None:
    """dist/work is a clone of this repository whose `main` is the commit to release. node_modules stays between releases."""
    if not (ctx.work / ".git").is_dir():
        shutil.rmtree(ctx.work, ignore_errors=True)
        ctx.git("clone", "-q", "--no-checkout", str(ctx.root), str(ctx.work))
    ctx.git("fetch", "-q", str(ctx.root), f"+refs/heads/{branch}:refs/remotes/release", cwd=ctx.work)
    ctx.git("checkout", "-q", "--force", "-B", "main", commit, cwd=ctx.work)
    ctx.git("clean", "-ffdq", cwd=ctx.work)


def build_screens(ctx: Ctx, commit: str) -> bytes:
    """Build the screens of the commit and return them as a .tar.gz."""
    folder = ctx.work / "frontend"
    out_dir = folder / "out"
    lock_copy = ctx.work / ".git" / "rebel-package-lock"  # which package-lock.json node_modules was made from
    lock = (folder / "package-lock.json").read_bytes()
    if not lock_copy.is_file() or lock_copy.read_bytes() != lock:
        shutil.rmtree(folder / "node_modules", ignore_errors=True)
    for old in (out_dir, folder / ".next"):
        shutil.rmtree(old, ignore_errors=True)
    log = ctx.out / "build.log"
    # npm: what it downloaded before is taken from its cache, and nothing is asked that the build does not need
    env = {**ctx.env, "npm_config_prefer_offline": "true", "npm_config_audit": "false", "npm_config_fund": "false"}
    try:
        ctx.build(ctx.work, out_dir, log, commit, env=env)
    except frontend.BuildError as exc:
        raise CannotRun(f"{exc}\nThe build log: {log}") from None
    lock_copy.write_bytes(lock)
    raw = io.BytesIO()
    with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as zipped, tarfile.open(fileobj=zipped, mode="w") as tar:
        for path in sorted(p for p in out_dir.rglob("*") if p.is_file()):
            _add(tar, path.relative_to(out_dir).as_posix(), path.read_bytes())
    return raw.getvalue()


def wheels(ctx: Ctx) -> list[Path]:
    """The Linux packages of server/requirements.lock; pip checks every checksum. Kept in dist/wheels for the next release."""
    lock = ctx.work / "server" / LOCK
    wanted = len(re.findall(r"^[^#\s]\S*==", lock.read_text(encoding="utf-8"), re.M))
    folder = ctx.out / "wheels" / sha256_file(lock)[:12]
    if len(list(folder.glob("*.whl"))) != wanted:
        shutil.rmtree(folder, ignore_errors=True)
        args = [ctx.python, "-m", "pip", "download", "-q", "--disable-pip-version-check", "--no-deps", "--require-hashes",
                "--only-binary=:all:", "--implementation", "cp", "--python-version", "3.12", "--dest", str(folder), "-r", str(lock)]
        for platform in ("manylinux_2_39_x86_64", "manylinux_2_28_x86_64", "manylinux_2_27_x86_64", "manylinux_2_17_x86_64", "manylinux2014_x86_64"):
            args += ["--platform", platform]
        ctx.command(args, "The Python packages for the server could not be downloaded", timeout=900)
    found = sorted(folder.glob("*.whl"))
    if len(found) != wanted:
        raise CannotRun(f"{len(found)} packages were downloaded, but {LOCK} names {wanted}.")
    return found


def _add(tar: tarfile.TarFile, name: str, data: bytes, mode: int = 0o644) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mode, info.mtime = len(data), mode, int(time.time())
    tar.addfile(info, io.BytesIO(data))


def server_files(ctx: Ctx) -> dict[str, bytes]:
    """The setup scripts and what they install, as committed (git's own bytes: Linux line endings on Windows too)."""
    names = ctx.git("ls-tree", "-r", "--name-only", "main", "server/", cwd=ctx.work).splitlines()
    files = {n.removeprefix("server/"): ctx.command(["git", "show", f"main:{n}"], f"git show {n} failed", ctx.work) for n in names}
    missing = [n for n in (*SCRIPTS, LOCK) if n not in files]
    if missing:
        raise Refused(f"This version has no server/{missing[0]}, so it cannot be put on a server.")
    broken = [n for n, data in files.items() if b"\r\n" in data]
    if broken:
        raise Refused(f"server/{broken[0]} was committed with Windows line endings; Linux cannot run it.")
    return files


def github_name(ctx: Ctx) -> str:
    """OWNER/NAME of the repository on GitHub, for `rebel-update --from-github`; empty when origin is somewhere else."""
    found = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", ctx.git("remote", "get-url", "origin"))
    return found.group(1) if found else ""


def make(ctx: Ctx, branch: str = "main") -> Path:
    commit = choose_commit(ctx, branch)
    ctx.out.mkdir(parents=True, exist_ok=True)
    ctx.say(f"Version  : {commit[:10]}  {ctx.git('log', '-1', '--format=%s', commit)}")
    checkout(ctx, branch, commit)
    contents = server_files(ctx)
    try:
        address, wrong = domain.read(ctx.work), domain.out_of_step(ctx.work)
    except ValueError as exc:
        raise Refused(f"{domain.SETTING}: {exc}") from None
    if wrong:
        raise Refused(f"{', '.join(wrong)}: another address than {address}. Run: python -m tools.server.domain, and commit.")
    ctx.say(f"Address  : https://{address}")
    ctx.say("Packages : downloading the Linux ones (once per list) ...")
    for wheel in wheels(ctx):
        contents[f"wheels/{wheel.name}"] = wheel.read_bytes()
    ctx.say("Screens  : building, a minute or two ...")
    contents["screens.tar.gz"] = build_screens(ctx, commit)
    bundle = ctx.out / "repo.bundle"
    ctx.git("bundle", "create", "-q", str(bundle), "main", cwd=ctx.work)
    contents["repo.bundle"] = bundle.read_bytes()
    bundle.unlink()
    migrations = sorted(p.name for p in (ctx.work / "migrations").glob("[0-9]*.sql"))
    made = time.strftime("%Y-%m-%d", ctx.now())
    manifest = {"format": 1, "commit": commit, "branch": branch, "made": made, "schema": int(migrations[-1][:3]), "python": "3.12",
                "github": github_name(ctx), "domain": address}
    contents["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    sums = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(contents.items()))
    contents["SHA256SUMS"] = sums.encode()

    name = f"rebel-release-{made}-{commit[:8]}"
    target = ctx.out / f"{name}.tar"
    partial = target.with_suffix(".partial")
    with tarfile.open(partial, "w") as tar:
        for inner, data in sorted(contents.items()):
            _add(tar, f"{name}/{inner}", data, 0o755 if inner in SCRIPTS else 0o644)
    os.replace(partial, target)
    ctx.say(f"\nRelease  : {target}\nSize     : {target.stat().st_size / 1e6:.1f} MB\nSHA-256  : {sha256_file(target)}")
    ctx.say("Next     : docs/RUNNING-server.md says how it gets to the server.")
    return target


def main(argv: list[str] | None = None, ctx: Ctx | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.server.make_release", description="Make the release file for the server.")
    parser.add_argument("--branch", default="main", help="try out another branch (default: main)")
    parser.add_argument("--out", type=Path, help="the folder to make it in (default: dist)")
    args = parser.parse_args(argv)
    ctx = ctx or Ctx()
    if args.out:
        ctx.out = args.out.resolve()
    try:
        make(ctx, args.branch)
    except Refused as exc:
        ctx.say(f"REFUSED: {exc}")
        return 1
    except CannotRun as exc:
        ctx.say(f"FAILED: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
