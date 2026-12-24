"""The update's second chance (tools/update_app/precheck.py): when the installed integrity check fails, the incoming
version's check, database changes and check again run on a copy. Fictional data; only the last tests run real processes."""

import hashlib
import subprocess
import tempfile
from pathlib import Path

import pytest

from db.connection import PROJECT_ROOT
from tools.update_app import precheck
from tools.update_app.context import Ctx
from tools.update_app.preflight import Plan
from tools.update_app.steps import run_update
from tests.update_app_harness import NEW, OLD, Args, FakeCtx, change_database, make_root, sha

FAILING = """PASS    a. Database health - integrity_check ok; 0 foreign-key violations
FAIL    m. Consignments - 3 checked; 1 problem
    FAIL order_items id=1 field=list_price stored=1 expected=2
FAILED: 1 problems
"""
PASSING = "PASS    a. Database health - integrity_check ok\nOK\n"


@pytest.fixture(autouse=True)
def temp_folder(tmp_path, monkeypatch):
    """The trial's temporary folder goes here, so the tests can see that nothing is left."""
    folder = tmp_path / "temp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


class TrialCtx(FakeCtx):
    """The three runs on the copy are scripted; `trial` holds their results in order."""

    export_error = None
    trial = None
    at_question = None

    def export_version(self, commit, folder):
        self.calls.append(f"export {commit[:1]}")
        folder.mkdir(parents=True)
        return self.export_error

    def _next(self, name, db):
        self.calls.append(name)
        assert db != self.db and db.is_file()  # a copy, never the shop database
        return self.trial.pop(0)

    def integrity_in(self, folder, db, timeout):
        return self._next("new check", db)

    def migrate_in(self, folder, db, timeout):
        change_database(db)
        return self._next("new migrate", db)

    def _ask(self, prompt):
        self.at_question = (self.text, sha(self.db), [p.name for p in self.logs.glob("update-*.log")])
        return super()._ask(prompt)


@pytest.fixture
def ctx(tmp_path):
    ctx = TrialCtx(make_root(tmp_path))
    ctx.integrity_results = [(1, FAILING), (0, PASSING)]
    ctx.trial = [(0, PASSING), (0, "MIGRATION OK\n"), (0, PASSING)]
    return ctx


def update(ctx, yes=False):
    return run_update(Args(yes=yes), ctx)


def log_text(ctx):
    (path,) = ctx.logs.glob("update-*.log")
    return path.read_text(encoding="utf-8")


def test_a_passing_installed_check_never_tries_the_new_version(ctx):
    ctx.integrity_results = []
    assert update(ctx) == 0
    assert not any(c.startswith("export") or c.startswith("new") for c in ctx.calls)


def test_the_new_version_clears_the_failure_and_says_so_before_asking(ctx, temp_folder):
    before = sha(ctx.db)
    assert update(ctx) == 0
    calls = [c for c in ctx.calls if c in ("new check", "new migrate", "ask", "stop", "backup") or c.startswith("export")]
    assert calls[:6] == [f"export {NEW[:1]}", "new check", "new migrate", "new check", "ask", "backup"]
    said, hashed, logs = ctx.at_question
    assert "m. Consignments" in said and "passes on a copy" in said and hashed == before and len(logs) == 1
    text = log_text(ctx)
    assert "installed integrity check failed: m. Consignments" in text and "the new version clears" in text
    assert "cleared by the new version" in text and "UPDATE DONE" in text
    assert list(temp_folder.iterdir()) == []


def test_saying_no_after_the_trial_changes_nothing(ctx, temp_folder):
    ctx.answers = ["no"]
    before = sha(ctx.db)
    assert update(ctx) == 1
    assert "stop" not in ctx.calls and "backup" not in ctx.calls and sha(ctx.db) == before
    assert list(temp_folder.iterdir()) == []


@pytest.mark.parametrize("stage, runs, words", [
    (0, 1, "its check failed"),
    (1, 2, "its database changes failed"),
    (2, 3, "its check after them failed"),
])
@pytest.mark.parametrize("result", [(1, "ModuleNotFoundError: No module named 'x'"), (2, "CANNOT RUN: x"), (127, "TimeoutExpired: 900 s")])
def test_a_failure_at_any_stage_refuses(ctx, temp_folder, stage, runs, words, result):
    ctx.trial[stage] = result
    before = sha(ctx.db)
    assert update(ctx) == 1
    assert words in ctx.text and "Nothing was changed" in ctx.text
    assert sum(c.startswith("new") for c in ctx.calls) == runs
    assert "ask" not in ctx.calls and "stop" not in ctx.calls and "backup" not in ctx.calls
    assert sha(ctx.db) == before and list(temp_folder.iterdir()) == []
    assert "REFUSED" in log_text(ctx)


def test_a_version_that_cannot_be_extracted_refuses(ctx, temp_folder):
    ctx.export_error = "bad object"
    assert update(ctx) == 1
    assert "could not be extracted: bad object" in ctx.text and "stop" not in ctx.calls
    assert list(temp_folder.iterdir()) == []


@pytest.mark.parametrize("report", [
    "FAIL    a. Database health - integrity_check FAILED\nFAILED: 1 problems\n",
    "ERROR   a. Database health - could not run: DatabaseError\nINCOMPLETE: 1 checks failed to run\n",
    "CANNOT RUN: not a Rebel Store Manager database\n",
])
def test_bad_database_health_refuses_without_trying(ctx, report):
    ctx.integrity_results = [(1, report)]
    assert update(ctx) == 1
    assert "already has problems" in ctx.text and not any(c.startswith("export") for c in ctx.calls)


def test_a_database_that_cannot_be_copied_refuses(ctx, temp_folder):
    ctx.db.write_bytes(b"not a database" * 100)
    assert update(ctx) == 1
    assert "could not run" in ctx.text and "stop" not in ctx.calls
    assert list(temp_folder.iterdir()) == []


# ------------------------------------------------------------------ real processes


class RealCtx(Ctx):
    database: Path

    @property
    def db(self):
        return self.database


class BrokenVersion(RealCtx):
    """An incoming version whose integrity check is the given source."""

    source = ""

    def export_version(self, commit, folder):
        package = folder / "tools" / "integrity_check"
        package.mkdir(parents=True)
        (folder / "tools" / "__init__.py").write_text("")
        (package / "__init__.py").write_text("")
        (package / "__main__.py").write_text(self.source)
        return None


@pytest.mark.parametrize("source, timeout, words", [
    ("import a_package_that_is_not_installed\n", 60, "ModuleNotFoundError"),
    ("import time\ntime.sleep(30)\n", 1, "TimeoutExpired"),
])
def test_a_missing_package_and_a_timeout_refuse(tmp_path, temp_folder, monkeypatch, source, timeout, words):
    monkeypatch.setattr(precheck, "TIMEOUT", timeout)
    real = BrokenVersion(out=lambda text: None)
    real.source, real.database = source, make_root(tmp_path) / "data" / "shop.db"
    before = sha(real.db)
    trial = precheck.try_incoming(real, Plan(OLD, NEW), FAILING)
    assert words in trial.refusal and trial.failed == ["m. Consignments"]
    assert sha(real.db) == before and list(temp_folder.iterdir()) == []


# The 7 December case: the installed check m failed on voided consignment sales whose line was repriced afterwards. The
# data was right and the check was wrong; 7d86d5a fixed the check.
OLD_VERSION = "7d86d5a~1"
BUILD_THE_CASE = """
import sys
from db.connection import get_connection, init_db
from db.consignees import add_consignee
from db.consignments import get_handover, record_consignment_sale, record_handover, update_handover
from db.order_voids import void_order
from db.adjustments import record_stock_adjustment
from db.products import add_product
from tests.helpers import cat

init_db(sys.argv[1])
conn = get_connection(sys.argv[1])
consignee = add_consignee(conn, "Fictional Consignee")
product = add_product(conn, "Fictional record", cat(conn, "VINYL"), 1_200_000, 900_000)
record_stock_adjustment(conn, "PRODUCT", product, 20, "ADJUSTMENT", unit_cost=500)
handover = record_handover(conn, consignee, [{"product_id": product, "quantity": 5, "unit_price": 840_000}],
                           handover_date="2026-10-10")
line = get_handover(conn, handover)["lines"][0]["id"]
sale = record_consignment_sale(conn, consignee, [{"consignment_line_id": line, "quantity": 1}], sale_date="2026-11-20")
void_order(conn, sale, "entered by mistake")
update_handover(conn, handover, lines=[{"line_id": line, "unit_price": 700_000}])
conn.commit()
conn.close()
"""


def _git(*args):
    return subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True)


def test_a_real_old_check_fails_and_the_real_new_version_clears_it(tmp_path, temp_folder):
    head = _git("rev-parse", "HEAD")
    if head.returncode != 0 or _git("cat-file", "-e", f"{OLD_VERSION}^{{commit}}").returncode != 0:
        pytest.skip("needs the git history")
    database = tmp_path / "shop" / "data" / "shop.db"
    database.parent.mkdir(parents=True)
    real = RealCtx(out=lambda text: None)
    real.database = database
    installed = tmp_path / "installed"
    assert real.export_version(OLD_VERSION, installed) is None
    script = installed / "build_the_case.py"
    script.write_text(BUILD_THE_CASE, encoding="utf-8")
    built = real.command([real.python, str(script), str(database)], cwd=installed, extra_env={"PYTHONPATH": str(installed)})
    assert built.returncode == 0, built.stderr

    code, report = real.integrity_in(installed, database, 120)
    assert code == 1 and precheck.health_passed(report) and precheck.failed_checks(report) == ["m. Consignments"], report

    before = hashlib.sha256(database.read_bytes()).hexdigest()
    trial = precheck.try_incoming(real, Plan(OLD_VERSION, head.stdout.strip()), report)
    assert trial.refusal is None, trial.refusal
    assert trial.failed == ["m. Consignments"]
    assert any("APPLIED" in entry for entry in trial.log)  # the newer migrations ran on the copy
    assert hashlib.sha256(database.read_bytes()).hexdigest() == before
    assert list(temp_folder.iterdir()) == []
