"""python -m tools.convert_to_consignment: a dry run writes nothing, --apply refuses while the app runs, backs up first, converts in one
transaction with the integrity checks inside it (a failure rolls everything back) and refuses a second time. Every test works on a
temporary database file given by --db; the app-running check is always injected (the real one scans local ports)."""

import hashlib
import shutil
from pathlib import Path

import pytest

import tools.convert_to_consignment.__main__ as cli
from db.closings import close_period
from db.adjustments import record_stock_adjustment
from db.connection import MIGRATIONS_DIR, get_connection, init_db
from db.consignees import add_consignee, update_consignee
from db.consignment_convert import stock_figures
from db.materials import add_material
from db.orders import record_order
from db.partners import add_partner
from db.products import add_product
from db.recipes import add_recipe_item
from tests.helpers import cat, sale_method
from tools.integrity_check.checks import run_checks
from tools.integrity_check.readonly import open_readonly, schema_version

INVOICE = "INV-000001"
DAY = "2026-11-02"


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def shop(tmp_path):
    """A database FILE in its own folder with the INV-000001 order (2 LPs + 3 made-to-order posters, PENDING, OTHER, dated DAY),
    a consignee, and a closed period over DAY."""
    folder = tmp_path / "shop"
    folder.mkdir()
    path = folder / "shop.db"
    init_db(str(path))
    conn = get_connection(str(path))
    lp = add_product(conn, "Test LP", cat(conn, "VINYL"), 3000, 2000)
    record_stock_adjustment(conn, "PRODUCT", lp, 10, "ADJUSTMENT", unit_cost=500)
    paper = add_material(conn, "Paper", "STOCK", 1_250, initial_stock=50)
    poster = add_product(conn, "Poster", cat(conn, "POSTER"), 50_000, 40_000, made_to_order=True)
    add_recipe_item(conn, poster, paper, 2)
    record_stock_adjustment(conn, "PRODUCT", poster, 1, "ADJUSTMENT", unit_cost=20_000)
    record_order(
        conn, "OTHER",
        [{"product_id": lp, "quantity": 2, "unit_price": 3000}, {"product_id": poster, "quantity": 3, "unit_price": 50_000}],
        status="PENDING", payment_method_id=sale_method(conn), order_date=DAY, packaging_kit_id=None,
    )
    consignee = add_consignee(conn, "Test Consignee", default_discount_bps=3000)
    add_partner(conn, "Solo", 100.0)
    close_period(conn, "2026-11-10")
    conn.close()
    return {"path": path, "consignee": consignee, "folder": folder}


def run(shop, *extra, apply=False, server=lambda p: None, **kwargs):
    lines: list[str] = []
    argv = ["--db", str(shop["path"]), "--invoice", INVOICE, "--consignee-id", str(shop["consignee"]), *extra]
    if apply:
        argv.append("--apply")
    code = cli.main(argv, out=lines.append, server_check=server, **kwargs)
    return code, "\n".join(lines)


def backups(shop) -> list[str]:
    folder = shop["folder"] / "backups"
    return sorted(p.name for p in folder.glob("pre-convert-*.db")) if folder.is_dir() else []


def read(path, sql):
    conn = get_connection(str(path))
    try:
        return [tuple(r) for r in conn.execute(sql)]
    finally:
        conn.close()


# ------------------------------------------------------------------ the dry run


def test_a_dry_run_rehearses_everything_and_does_not_touch_the_file(shop):
    before = sha(shop["path"])
    code, text = run(shop)
    assert code == 0, text
    assert sha(shop["path"]) == before and "unchanged" in text
    assert backups(shop) == [] and not (shop["folder"] / "backups").exists()  # no backup either: nothing is written
    assert "dry run, changes nothing" in text and "Dry run only" in text
    assert "CLOSED DAY OVERRIDE" in text and "2026-11-02" in text  # the override is announced
    assert "این روز در دورهٔ بسته‌شدهٔ" in text and "ثبت آن سود آن دوره را تغییر می‌دهد" in text  # the screens' warning
    assert "Rehearsed: hand-over CON-000001" in text
    assert "3 movements re-pointed" in text
    # goods out, the day's P&L delta and the stock proof, all printed
    assert "units    : 0 -> 5" in text
    assert "revenue      : 156000 -> 0   (-156000)" in text and "COGS         : 25999 -> 0   (-25999)" in text, text
    assert "orders       : 1 -> 0   (-1)" in text
    assert "every current_stock and unit_cost is UNCHANGED" in text
    assert "m=PASS" in text and "i=PASS" in text
    assert read(shop["path"], "SELECT status FROM orders") == [("PENDING",)]
    assert read(shop["path"], "SELECT COUNT(*) FROM consignments") == [(0,)]


# ------------------------------------------------------------------ apply


def test_apply_backs_up_first_converts_and_leaves_every_integrity_check_clean(shop):
    conn = get_connection(str(shop["path"]))
    stock_before = stock_figures(conn)
    conn.close()
    code, text = run(shop, apply=True)
    assert code == 0, text
    made = backups(shop)
    assert len(made) == 1 and made[0].startswith("pre-convert-") and made[0].endswith(".db")
    backup_path = shop["folder"] / "backups" / made[0]
    assert f"Backup   : {backup_path}" in text  # the path is printed
    assert "DONE. The conversion was written in one transaction." in text and "Written: hand-over CON-000001" in text
    # the backup is the database as it was
    assert read(backup_path, "SELECT status FROM orders") == [("PENDING",)]
    assert read(backup_path, "SELECT COUNT(*) FROM consignments") == [(0,)]
    # the database now
    assert read(shop["path"], "SELECT status, void_reason FROM orders")[0][0] == "VOIDED"
    assert read(shop["path"], "SELECT consignment_number, from_order_id, handover_date FROM consignments")[0][:2] == ("CON-000001", 1)
    assert read(shop["path"], "SELECT COUNT(*) FROM stock_movements WHERE reference_consignment_id IS NOT NULL") == [(3,)]
    conn = get_connection(str(shop["path"]))
    assert stock_figures(conn) == stock_before
    conn.close()
    assert "OK" in text.splitlines()  # the integrity check after the commit
    reader = open_readonly(shop["path"])
    try:
        results = run_checks(reader, schema_version(reader)[0])
    finally:
        reader.close()
    assert all(not r.fails and r.error is None for r in results)
    assert {r.key: r.status for r in results if r.key == "m"} == {"m": "PASS"}


def test_a_second_apply_is_refused_and_writes_nothing_not_even_a_backup(shop):
    assert run(shop, apply=True)[0] == 0
    before, backups_before = sha(shop["path"]), backups(shop)
    code, text = run(shop, apply=True)
    assert code == 1
    assert "REFUSED" in text and "already converted to hand-over CON-000001" in text and "Nothing was changed" in text
    assert sha(shop["path"]) == before and backups(shop) == backups_before
    code, text = run(shop)  # a dry run says the same
    assert code == 1 and "already converted" in text


def test_apply_is_refused_while_the_app_runs_or_the_file_is_locked(shop):
    before = sha(shop["path"])
    code, text = run(shop, apply=True, server=lambda p: "the app is running (pid 4242, port 8000)")
    assert code == 1 and "REFUSED: the app is running (pid 4242, port 8000)" in text and "stop-rebel.cmd" in text
    assert sha(shop["path"]) == before and backups(shop) == []
    import sqlite3

    blocker = sqlite3.connect(shop["path"], isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")
    try:
        code, text = run(shop, apply=True)
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()
    assert code == 1 and "locked" in text and backups(shop) == []


def test_a_failed_integrity_check_rolls_the_whole_conversion_back(shop):
    before_rows = {t: read(shop["path"], f"SELECT * FROM {t} ORDER BY 1") for t in ("orders", "order_items", "stock_movements", "products", "materials")}
    calls = {"n": 0}

    def fails_on_the_real_run(conn):
        calls["n"] += 1
        return (["c. Orders - boom"], {}) if calls["n"] >= 2 else cli.verify(conn)  # the rehearsal passes, the real run does not

    code, text = run(shop, apply=True, check=fails_on_the_real_run)
    assert code == 1 and "ROLLED BACK" in text and "boom" in text and "The database is as it was" in text
    made = backups(shop)
    assert len(made) == 1 and f"The backup stays at {shop['folder'] / 'backups' / made[0]}" in text
    for table, rows in before_rows.items():
        assert read(shop["path"], f"SELECT * FROM {table} ORDER BY 1") == rows, table
    assert read(shop["path"], "SELECT COUNT(*) FROM consignments") == [(0,)] and read(shop["path"], "SELECT COUNT(*) FROM consignment_lines") == [(0,)]
    assert read(shop["path"], "SELECT status FROM orders") == [("PENDING",)]
    assert read(shop["path"], "SELECT COUNT(*) FROM audit_log WHERE operation = 'convert_order_to_consignment'") == [(0,)]  # rolled back too


def test_a_failed_integrity_check_in_the_rehearsal_stops_a_dry_run_and_an_apply_before_any_write(shop):
    before = sha(shop["path"])
    code, text = run(shop, check=lambda conn: (["m. Consignments - boom"], {}))
    assert code == 1 and "REFUSED by the rehearsal" in text and "boom" in text and sha(shop["path"]) == before
    code, text = run(shop, apply=True, check=lambda conn: (["m. Consignments - boom"], {}))
    assert code == 1 and sha(shop["path"]) == before and backups(shop) == []  # no backup: it never got that far


def test_a_changed_stock_level_or_cost_aborts_and_rolls_back(shop, monkeypatch):
    real = cli.stock_figures
    calls = {"n": 0}

    def drifting(conn):
        figures = real(conn)
        calls["n"] += 1
        if calls["n"] == 4:  # the real run's "after" snapshot (calls 1-2 are the rehearsal's before / after, 3 is the real "before")
            first = next(iter(figures["products"]))
            figures["products"][first] = (figures["products"][first][0] + 1, figures["products"][first][1])
        return figures

    monkeypatch.setattr(cli, "stock_figures", drifting)
    before_orders = read(shop["path"], "SELECT * FROM orders")
    code, text = run(shop, apply=True)
    assert code == 1 and "ROLLED BACK" in text and "stock level or unit cost changed" in text
    assert read(shop["path"], "SELECT * FROM orders") == before_orders and read(shop["path"], "SELECT COUNT(*) FROM consignments") == [(0,)]


# ------------------------------------------------------------------ refusals and exit codes


def test_a_missing_or_inactive_consignee_and_an_unknown_order_are_refused(shop):
    before = sha(shop["path"])
    lines: list[str] = []
    code = cli.main(["--db", str(shop["path"]), "--invoice", INVOICE, "--consignee-id", "9999"], out=lines.append, server_check=lambda p: None)
    assert code == 1 and "REFUSED" in "\n".join(lines) and "does not exist" in "\n".join(lines)
    conn = get_connection(str(shop["path"]))
    update_consignee(conn, shop["consignee"], is_active=0)
    conn.close()
    inactive = sha(shop["path"])
    code, text = run(shop, apply=True)
    assert code == 1 and "is not active" in text and sha(shop["path"]) == inactive and backups(shop) == []
    conn = get_connection(str(shop["path"]))
    update_consignee(conn, shop["consignee"], is_active=1)
    conn.close()
    lines = []
    code = cli.main(["--db", str(shop["path"]), "--invoice", "INV-009999", "--consignee-id", str(shop["consignee"])], out=lines.append)
    assert code == 1 and "There is no order INV-009999" in "\n".join(lines)
    assert before != inactive  # (the consignee edit itself changed the file; the refusals did not)


def test_a_discount_option_changes_the_prices(shop):
    code, text = run(shop, "--discount-bps", "5000")
    assert code == 0 and "discount 50%" in text
    bad, text = run(shop, "--discount-bps", "10001")
    assert bad == 1 and "REFUSED" in text


def test_it_cannot_run_without_a_database_a_file_or_a_migrated_schema(shop, tmp_path):
    with pytest.raises(SystemExit) as info:  # --db is required: there is no default database
        cli.main(["--invoice", INVOICE, "--consignee-id", "1"], out=lambda s: None)
    assert info.value.code == 2
    lines: list[str] = []
    code = cli.main(["--db", str(tmp_path / "nowhere.db"), "--invoice", INVOICE, "--consignee-id", "1"], out=lines.append)
    assert code == 2 and "database file not found" in "\n".join(lines)
    old_dir = tmp_path / "to_016"
    old_dir.mkdir()
    for p in MIGRATIONS_DIR.glob("*.sql"):
        if p.name[:3] <= "016":
            shutil.copy(p, old_dir / p.name)
    old = tmp_path / "old" / "shop.db"
    old.parent.mkdir()
    init_db(str(old), migrations_dir=old_dir)
    before = sha(old)
    lines = []
    code = cli.main(["--db", str(old), "--invoice", INVOICE, "--consignee-id", "1", "--apply"], out=lines.append, server_check=lambda p: None)
    assert code == 2 and "schema 016" in "\n".join(lines) and "020" in "\n".join(lines)
    assert sha(old) == before and not (old.parent / "backups").exists()


def test_the_default_checks_are_the_real_ones():
    """The app-running check and the lock check are go_live_reset's (the pid file next to the database, then local ports)."""
    from tools.go_live_reset.__main__ import server_running

    assert cli.main.__kwdefaults__["server_check"] is server_running
