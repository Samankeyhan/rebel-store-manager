"""When the INSTALLED integrity check fails, the incoming version may be the fix (a check that was wrong). So the incoming
version is extracted outside the project, the database is copied there, and its check, its migrations and its check again
run on that copy. The update goes on only if all three succeed; any error, timeout or missing package refuses it.
Never tried when database health (check a) did not pass or the database could not be read. The real database is only read,
the app keeps running, and the folder (it holds a copy of the shop data) is removed."""

import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from tools.update_app.context import Ctx
from tools.update_app.fsutil import sqlite_copy
from tools.update_app.preflight import Plan

TIMEOUT = 900  # seconds for each of the three runs
_HEALTH = re.compile(r"^(PASS|WARN)\s+a\. ", re.MULTILINE)
_FAILED = re.compile(r"^(?:FAIL|ERROR)\s+(\S+\. .+?)(?: - .*)?$", re.MULTILINE)


@dataclass
class Trial:
    failed: list[str]  # the installed checks that did not pass
    refusal: str | None = None  # why the incoming version does not clear them; None = it does
    log: list[str] = field(default_factory=list)


def health_passed(report: str) -> bool:
    """The installed report shows check a (database health) as run and without a problem."""
    return _HEALTH.search(report) is not None


def failed_checks(report: str) -> list[str]:
    return _FAILED.findall(report)


def try_incoming(ctx: Ctx, plan: Plan, report: str) -> Trial:
    trial = Trial(failed_checks(report))
    trial.log.append(f"installed integrity check failed: {', '.join(trial.failed) or '(see the report)'}")
    trial.log.append(report.strip()[-6000:])
    work = Path(tempfile.mkdtemp(prefix="rebel-update-check-"))
    try:
        folder = work / "incoming"
        copy = folder / "data" / "shop.db"
        error = ctx.export_version(plan.new_head, folder)
        if error is not None:
            trial.refusal = f"the new version could not be extracted: {error}"
            return trial
        sqlite_copy(ctx.db, copy)
        for label, run in (("its check", ctx.integrity_in), ("its database changes", ctx.migrate_in), ("its check after them", ctx.integrity_in)):
            code, text = run(folder, copy, TIMEOUT)
            trial.log.append(f"new version on a copy, {label}: exit {code}\n{text.strip()[-6000:]}")
            if code != 0:
                last = "\n".join(text.strip().splitlines()[-8:])
                trial.refusal = f"{label} failed on the copy (exit {code}):\n{last}"
                return trial
    except Exception as exc:  # anything at all: refuse
        trial.refusal = f"the trial on a copy could not run ({type(exc).__name__}: {exc})"
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if work.exists():
            ctx.out(f"WARNING: could not remove {work}. It holds a copy of your data: delete that folder by hand.")
    return trial
