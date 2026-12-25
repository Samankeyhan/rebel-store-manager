"""python -m tools.link_discount_reasons (accounting-rules section 7): a dry run prints every change and writes nothing; --apply
refuses while the app runs, backs up first, links in one audited transaction with the integrity checks inside it (a failure
rolls everything back) and refuses a second run. Only `discount_reason_id` changes. Fictional data in temporary files only."""

import hashlib
import json
import shutil
import sqlite3
from pathlib import Path

import pytest

import tools.link_discount_reasons.__main__ as cli
from db.adjustments import record_stock_adjustment
from db.closings import close_period
from db.connection import MIGRATIONS_DIR, get_connection, init_db
from db.consignees import add_consignee
from db.consignments import get_handover, record_consignment_sale, record_handover
from db.discount_reason_link import APPROVED, OPERATION, link_discount_reasons, plan_link
from db.discount_reasons import update_discount_reason
from db.discount_report import get_discount_report
from db.errors import ConflictError, NotFoundError
from db.order_voids import void_order
from db.orders import record_order
from db.partners import add_partner
from db.products import add_product
from db.reports import get_profit_and_loss
from tests.helpers import cat, sale_method

APPROVED_TEXTS = [text for texts in APPROVED.values() for text in texts]
# Not in the approved list: near misses, a text of its own, and what migration 021 or the app links itself.
LEFT_ALONE = ["free shipping", "FIRST", "first ", "Black Friday  + First", "gift"]
DAY = "2026-10-10"


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path, sql, *params):
    conn = get_connection(str(path))
    try:
        return [tuple(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


@pytest.fixture
def shop(tmp_path):
    """One order per typed text (1,000 off 5,000), one without a reason, one with a preset, a closed period over them all; the
    first order is voided. The texts are written straight into the rows, as they came through migration 021."""
    folder = tmp_path / "shop"
    folder.mkdir()
    path = folder / "shop.db"
    init_db(str(path))
    conn = get_connection(str(path))
    lp = add_product(conn, "Fictional LP", cat(conn, "VINYL"), 5000, 4000)
    record_stock_adjustment(conn, "PRODUCT", lp, 100, "ADJUSTMENT", unit_cost=500)
    method = sale_method(conn)
    ids = {}
    for text in [*APPROVED_TEXTS, *LEFT_ALONE, None, "preset"]:
        extra = {"discount_reason_id": 4} if text == "preset" else {}
        ids[text] = record_order(
            conn, "WEBSITE", [{"product_id": lp, "quantity": 1, "unit_price": 5000, "discount_amount": 1000, **extra}],
            status="COMPLETED", payment_method_id=method, order_date=DAY,
        )
        if text not in (None, "preset"):
            conn.execute("UPDATE order_items SET discount_reason = ? WHERE order_id = ?", (text, ids[text]))
    void_order(conn, ids["first"], "typed twice")
    add_partner(conn, "Solo", 100.0)
    close_period(conn, "2026-10-20")
    conn.close()
    return {"path": path, "folder": folder, "ids": ids, "product": lp}


def run(shop, apply=False, server=lambda p: None, **kwargs):
    lines: list[str] = []
    argv = ["--db", str(shop["path"]), *(["--apply"] if apply else [])]
    code = cli.main(argv, out=lines.append, server_check=server, **kwargs)
    return code, "\n".join(lines)


def backups(shop) -> list[str]:
    folder = shop["folder"] / "backups"
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def linked(path) -> dict:
    rows = read(path, "SELECT i.discount_reason, r.name FROM order_items i LEFT JOIN discount_reasons r ON r.id = i.discount_reason_id "
                      "WHERE i.discount_reason IS NOT NULL")
    return dict(rows)


# ------------------------------------------------------------------ the mapping


def test_the_mapping_is_the_approved_one():
    assert {k: set(v) for k, v in APPROVED.items()} == {
        "خرید اول": {"first"},
        "بلک فرایدی": {
            "black friday", "black Friday", "Black friday", "black friday + first", "Black Friday + First", "first + black friday",
            "Black Friday and first", "Black Friday and First", "Black friday and First", "First and Black Friday",
            "first and black friday", "black friday و اعتبار", "black friday + اعتبار",
        },
        "اعتبار": {"اعتبار استفاده شده."},
    }
    assert len(APPROVED_TEXTS) == len(set(APPROVED_TEXTS))  # no text has two presets


# ------------------------------------------------------------------ the dry run


def test_a_dry_run_prints_each_change_and_does_not_touch_the_file(shop):
    before = sha(shop["path"])
    code, text = run(shop)
    assert code == 0, text
    assert sha(shop["path"]) == before and backups(shop) == []
    assert "dry run, changes nothing" in text and "Dry run only" in text and "unchanged" in text
    assert f"Lines to link  : {len(APPROVED_TEXTS)}" in text
    table = [line for line in text.splitlines() if "INV-" in line]
    assert len(table) == len(APPROVED_TEXTS)  # one printed row per line
    for preset, texts in APPROVED.items():
        for typed in texts:
            (invoice,) = read(shop["path"], "SELECT invoice_number FROM orders WHERE id = ?", shop["ids"][typed])[0]
            row = next(line for line in table if invoice in line)
            assert row.endswith(f'"{typed}" -> «{preset}»') and DAY in row and "1000" in row
    assert "NOT linked" in text and all(f'"{t}"' in text for t in LEFT_ALONE)
    assert "s=PASS" in text


# ------------------------------------------------------------------ apply


def test_apply_backs_up_then_changes_only_the_link_and_logs_one_operation(shop):
    conn = get_connection(str(shop["path"]))
    pnl, report = get_profit_and_loss(conn), get_discount_report(conn)
    conn.close()
    items = read(shop["path"], "SELECT id, order_id, product_id, quantity, list_price, discount_amount, discount_reason, unit_price, "
                               "unit_cost_at_time, order_discount_share FROM order_items ORDER BY id")
    orders, closings = read(shop["path"], "SELECT * FROM orders ORDER BY id"), read(shop["path"], "SELECT * FROM period_closings")
    last_log = read(shop["path"], "SELECT MAX(id) FROM audit_log")[0][0]

    code, text = run(shop, apply=True)
    assert code == 0, text
    assert "DONE" in text and "OK" in text.splitlines()
    made = backups(shop)
    assert len(made) == 1 and made[0].startswith("pre-link-reasons-") and str(shop["folder"] / "backups" / made[0]) in text
    assert set(linked(shop["folder"] / "backups" / made[0]).values()) == {None}  # the backup is the database as it was

    expected = {t: preset for preset, texts in APPROVED.items() for t in texts}
    assert linked(shop["path"]) == {**expected, **dict.fromkeys(LEFT_ALONE)}
    # every other value is the same: the typed text, the amounts, the orders (settled, voided, closed days), the closing
    assert read(shop["path"], "SELECT id, order_id, product_id, quantity, list_price, discount_amount, discount_reason, unit_price, "
                              "unit_cost_at_time, order_discount_share FROM order_items ORDER BY id") == items
    assert read(shop["path"], "SELECT * FROM orders ORDER BY id") == orders
    assert read(shop["path"], "SELECT * FROM period_closings") == closings
    assert read(shop["path"], "SELECT discount_reason, discount_reason_id FROM order_items WHERE order_id = ?", shop["ids"][None]) == [(None, None)]
    assert read(shop["path"], "SELECT discount_reason_id FROM order_items WHERE order_id = ?", shop["ids"]["preset"]) == [(4,)]
    conn = get_connection(str(shop["path"]))
    after = get_discount_report(conn)
    assert get_profit_and_loss(conn) == pnl and after["total"] == report["total"] and after["order_count"] == report["order_count"]
    conn.close()
    assert {r["name"]: r["order_count"] for r in after["reasons"]}["بلک فرایدی"] == len(APPROVED["بلک فرایدی"])

    # one audited operation: one UPDATE per line, holding only the link
    log = read(shop["path"], "SELECT entity_type, action, operation, op_id, before_json, after_json FROM audit_log WHERE id > ?", last_log)
    assert len(log) == len(APPROVED_TEXTS) and len({row[3] for row in log}) == 1 and log[0][3]
    assert {row[:3] for row in log} == {("order_items", "UPDATE", OPERATION)}
    assert all(json.loads(row[4]) == {"discount_reason_id": None} and set(json.loads(row[5])) == {"discount_reason_id"} for row in log)


def test_a_second_run_is_refused_even_when_a_new_line_has_an_old_text(shop):
    assert run(shop, apply=True)[0] == 0
    conn = get_connection(str(shop["path"]))
    conn.execute("UPDATE order_items SET discount_reason = 'first' WHERE order_id = ?", (shop["ids"][None],))
    conn.close()
    before, made = sha(shop["path"]), backups(shop)
    for apply in (True, False):
        code, text = run(shop, apply=apply)
        assert code == 1 and "REFUSED" in text and "already linked" in text and "Nothing was changed" in text
    assert sha(shop["path"]) == before and backups(shop) == made


def test_apply_is_refused_while_the_app_runs_or_the_file_is_locked(shop):
    before = sha(shop["path"])
    code, text = run(shop, apply=True, server=lambda p: "the app is running (pid 4242, port 8000)")
    assert code == 1 and "REFUSED: the app is running (pid 4242, port 8000)" in text and "stop-rebel.cmd" in text
    blocker = sqlite3.connect(shop["path"], isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")
    try:
        code, text = run(shop, apply=True)
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()
    assert code == 1 and "locked" in text
    assert sha(shop["path"]) == before and backups(shop) == []


def test_a_failed_check_on_the_real_run_rolls_everything_back(shop):
    tables = ("orders", "order_items", "audit_log", "discount_reasons")
    rows = {t: read(shop["path"], f"SELECT * FROM {t} ORDER BY 1") for t in tables}
    calls = {"n": 0}

    def fails_the_second_time(conn):
        calls["n"] += 1
        return (["s. Order discounts - boom"], {}) if calls["n"] >= 2 else cli.verify(conn)

    code, text = run(shop, apply=True, check=fails_the_second_time)
    assert code == 1 and "ROLLED BACK" in text and "boom" in text and len(backups(shop)) == 1
    assert {t: read(shop["path"], f"SELECT * FROM {t} ORDER BY 1") for t in tables} == rows
    assert run(shop, apply=True)[0] == 0  # it did not count as a run


def test_a_failed_check_in_the_rehearsal_stops_an_apply_before_the_backup(shop):
    before = sha(shop["path"])
    code, text = run(shop, apply=True, check=lambda conn: (["s. Order discounts - boom"], {}))
    assert code == 1 and "REFUSED by the rehearsal" in text and sha(shop["path"]) == before and backups(shop) == []


def test_any_other_changed_value_aborts(shop, monkeypatch):
    real = cli.link_discount_reasons

    def also_changes_an_amount(conn):
        plan = real(conn)
        conn.execute("UPDATE orders SET notes = 'x' WHERE id = ?", (shop["ids"]["gift"],))
        return plan

    monkeypatch.setattr(cli, "link_discount_reasons", also_changes_an_amount)
    before = sha(shop["path"])
    code, text = run(shop, apply=True)
    assert code == 1 and "a value other than the linked reason changed" in text and sha(shop["path"]) == before


# ------------------------------------------------------------------ the presets, consignment, what cannot run


def test_a_renamed_preset_is_refused_and_a_deactivated_one_still_gets_its_old_lines(shop):
    conn = get_connection(str(shop["path"]))
    update_discount_reason(conn, 1, name="مشتری تازه")
    with pytest.raises(NotFoundError):
        plan_link(conn)
    update_discount_reason(conn, 1, name="خرید اول", is_active=0)
    conn.close()
    assert run(shop, apply=True)[0] == 0
    assert linked(shop["path"])["first"] == "خرید اول"


def test_a_consignment_line_is_never_linked(shop):
    conn = get_connection(str(shop["path"]))
    consignee = add_consignee(conn, "Test Consignee", default_discount_bps=3000)
    handover = record_handover(conn, consignee, [{"product_id": shop["product"], "quantity": 2}])
    line = get_handover(conn, handover)["lines"][0]["id"]
    sale = record_consignment_sale(conn, consignee, [{"consignment_line_id": line, "quantity": 1}])
    conn.execute("UPDATE order_items SET discount_reason = 'first' WHERE order_id = ?", (sale,))
    plan = link_discount_reasons(conn)
    assert sale not in {c["order_id"] for c in plan["changes"]}
    assert conn.execute("SELECT discount_reason_id FROM order_items WHERE order_id = ?", (sale,)).fetchone()[0] is None
    conn.close()


def test_nothing_to_link_is_refused(tmp_path):
    path = tmp_path / "empty.db"
    init_db(str(path))
    conn = get_connection(str(path))
    with pytest.raises(ConflictError):
        link_discount_reasons(conn)
    conn.close()


def test_it_cannot_run_without_a_database_a_file_or_the_newest_schema(tmp_path):
    with pytest.raises(SystemExit) as info:  # --db is required: there is no default database
        cli.main([], out=lambda s: None)
    assert info.value.code == 2
    lines: list[str] = []
    assert cli.main(["--db", str(tmp_path / "nowhere.db")], out=lines.append) == 2 and "not found" in lines[-1]
    folder = tmp_path / "to_020"
    folder.mkdir()
    for p in MIGRATIONS_DIR.glob("*.sql"):
        if p.name[:3] <= "020":
            shutil.copy(p, folder / p.name)
    old = tmp_path / "old.db"
    init_db(str(old), migrations_dir=folder)
    before = sha(old)
    assert cli.main(["--db", str(old), "--apply"], out=lines.append, server_check=lambda p: None) == 2
    assert "schema 020" in lines[-1] and sha(old) == before


def test_the_default_checks_are_the_real_ones():
    from tools.go_live_reset.__main__ import server_running

    assert cli.main.__kwdefaults__["server_check"] is server_running
    assert cli.main.__kwdefaults__["check"] is cli.verify
