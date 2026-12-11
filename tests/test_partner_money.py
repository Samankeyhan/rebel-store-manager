"""Partner money (accounting-rules section 11): share history, withdrawals and deposits, balances, the advance preview,
closings, and integrity check p. Fictional data; "today" is fixed at 8 December 2026 (17 Azar 1405)."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

import db.distributions
import db.orders
import db.partner_shares
import db.timeutil
from api.main import app
from db.closings import close_period, list_closings, preview_closing, reopen_closing
from db.distributions import get_distributable_by_month, paid_out_through
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.expenses import add_expense, add_expense_category, update_expense
from db.orders import record_order
from db.partner_balances import get_partner_balances, get_partner_detail, preview_partner_movement
from db.partner_money import (
    delete_partner_movement,
    list_partner_movements,
    record_partner_movement,
    update_partner_movement,
)
from db.partner_shares import delete_share_set, list_share_sets, set_partner_shares, shares_in_force
from db.partners import add_partner, deactivate_partner, get_partner, list_partners
from db.period_lock import latest_closing
from tests.helpers import old_payout, sale_method, stocked_product
from tools.integrity_check.checks import run_checks

TODAY = date(2026, 12, 8)
MEHR, ABAN, AZAR = (1405, 7), (1405, 8), (1405, 9)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    for module in (db.distributions, db.partner_shares, db.timeutil, db.orders):
        monkeypatch.setattr(module, "today_local", lambda conn=None: TODAY)


@pytest.fixture
def shop(test_db):
    """Two partners, 60/40 from Mehr 1405, and sales of 2500 profit a unit (3000 − 500 cost) in Mehr, Aban and Azar."""
    conn = test_db
    product = stocked_product(conn)
    method = sale_method(conn)

    def sell(day, quantity):
        return record_order(conn, "IN_PERSON", [{"product_id": product, "quantity": quantity, "unit_price": 3000}],
                            payment_method_id=method, packaging_kit_id=None, status="PAID", order_date=day)

    ali = add_partner(conn, "Ali", 60)
    sara = add_partner(conn, "Sara", 40)
    set_first(conn, [(ali, 6000), (sara, 4000)], MEHR)
    sell("2026-10-01", 4)      # Mehr: 10 000
    sell("2026-11-01", 2)      # Aban: 5 000
    sell("2026-12-01", 1)      # Azar: 2 500
    return {"conn": conn, "ali": ali, "sara": sara, "sell": sell, "product": product}


def set_first(conn, lines, month):
    """The first share set may be for any month."""
    return set_partner_shares(conn, *month, [{"partner_id": p, "basis_points": bp} for p, bp in lines])


def shares(conn, lines, month=AZAR, new=None):
    return set_partner_shares(conn, *month, [{"partner_id": p, "basis_points": bp} for p, bp in lines], new_partners=new)


def balance(conn, partner_id):
    return next(p for p in get_partner_balances(conn)["partners"] if p["partner_id"] == partner_id)


def checks_pass(conn):
    results = {r.key: r for r in run_checks(conn, 19)}
    for key in ("g", "o", "p"):
        assert results[key].status == "PASS", (key, results[key].fails, results[key].error)


def refused(code, call, *args, **kwargs):
    with pytest.raises((ConflictError, ValidationError)) as raised:
        call(*args, **kwargs)
    assert raised.value.code == code
    return raised.value.details


# ------------------------------------------------------------------ earnings and shares


def test_each_month_is_split_by_the_shares_in_force_and_the_balances_add_up_to_available(shop):
    conn = shop["conn"]
    totals = get_partner_balances(conn)
    assert (balance(conn, shop["ali"])["earned"], balance(conn, shop["sara"])["earned"]) == (10_500, 7_000)
    assert totals["total"]["balance"] == totals["available"] == get_distributable_by_month(conn)["total"]["available"] == 17_500
    checks_pass(conn)


def test_a_share_change_leaves_the_months_before_it_alone(shop):
    conn = shop["conn"]
    shares(conn, [(shop["ali"], 2000), (shop["sara"], 8000)], AZAR)
    assert shares_in_force(conn, *MEHR) == {shop["ali"]: 6000, shop["sara"]: 4000}
    assert shares_in_force(conn, *ABAN) == {shop["ali"]: 6000, shop["sara"]: 4000}
    assert shares_in_force(conn, 1404, 1) == {shop["ali"]: 6000, shop["sara"]: 4000}  # before the first set: the first set
    months = get_partner_detail(conn, shop["ali"])["months"]
    assert [(m["jalali_month"], m["share_bp"], m["earned"]) for m in months] == [(7, 6000, 6000), (8, 6000, 3000), (9, 2000, 500)]
    checks_pass(conn)


def test_shares_of_an_ended_month_cannot_change_and_must_add_up(shop):
    conn = shop["conn"]
    lines = [{"partner_id": shop["ali"], "basis_points": 10000}]
    assert refused(ErrorCode.SHARE_MONTH_PAST, set_partner_shares, conn, *ABAN, lines) == {"jalali_year": 1405, "jalali_month": 8}
    short = [{"partner_id": shop["ali"], "basis_points": 9999}]
    assert refused(ErrorCode.SHARE_SUM, set_partner_shares, conn, *AZAR, short) == {"total_basis_points": 9999}
    with pytest.raises(ValidationError):  # listed twice
        shares(conn, [(shop["ali"], 5000), (shop["ali"], 5000)])
    with pytest.raises(NotFoundError):
        shares(conn, [(999, 10000)])


def test_a_set_of_this_month_is_replaced_and_only_a_later_or_current_non_first_one_can_be_deleted(shop):
    conn = shop["conn"]
    first = list_share_sets(conn)["sets"][0]
    assert (first["editable"], first["deletable"]) == (0, 0)
    set_id = shares(conn, [(shop["ali"], 5000), (shop["sara"], 5000)])
    assert shares(conn, [(shop["ali"], 7000), (shop["sara"], 3000)]) == set_id
    assert shares_in_force(conn, *AZAR) == {shop["ali"]: 7000, shop["sara"]: 3000}
    refused(ErrorCode.SHARE_SET_NOT_DELETABLE, delete_share_set, conn, first["id"])
    delete_share_set(conn, set_id)
    assert shares_in_force(conn, *AZAR) == {shop["ali"]: 6000, shop["sara"]: 4000}


def test_a_partner_added_mid_year_earns_from_that_month(shop):
    conn = shop["conn"]
    shares(conn, [(shop["ali"], 4000), (shop["sara"], 3000)], AZAR, new=[{"name": "Nima", "basis_points": 3000}])
    nima = next(p["id"] for p in list_partners(conn) if p["name"] == "Nima")
    assert balance(conn, nima)["earned"] == 750
    assert [m["jalali_month"] for m in get_partner_detail(conn, nima)["months"]] == [9]
    assert get_partner_balances(conn)["total"]["balance"] == 17_500
    checks_pass(conn)


def test_a_leaving_partner_keeps_history_is_settled_to_zero_and_made_inactive(shop):
    conn = shop["conn"]
    ali, sara = shop["ali"], shop["sara"]
    refused(ErrorCode.PARTNER_HAS_SHARE, deactivate_partner, conn, sara)
    shares(conn, [(ali, 10000)])  # Sara is dropped from Azar on
    assert get_partner(conn, sara)["is_active"] == 1
    leaving = balance(conn, sara)
    assert (leaving["leaving"], leaving["share_bp"], leaving["earned"], leaving["balance"]) == (1, 0, 6_000, 6_000)
    record_partner_movement(conn, sara, "WITHDRAWAL", leaving["balance"], "2026-12-08")  # «تسویه»
    assert balance(conn, sara)["balance"] == 0
    deactivate_partner(conn, sara)
    after = balance(conn, sara)
    assert (after["is_active"], after["leaving"], after["has_history"], after["balance"]) == (0, 1, 1, 0)
    totals = get_partner_balances(conn)
    assert totals["total"]["earned"] == 17_500 and totals["total"]["balance"] == totals["available"] == 17_500 - 6_000
    detail = get_partner_detail(conn, sara)
    assert detail["movements"][0]["amount"] == 6_000 and [m["earned"] for m in detail["months"]] == [4_000, 2_000, 0]  # Azar: only the withdrawal
    checks_pass(conn)


def test_without_a_share_set_nothing_is_earned_and_the_profit_is_unallocated(test_db):
    product = stocked_product(test_db)
    record_order(test_db, "IN_PERSON", [{"product_id": product, "quantity": 1, "unit_price": 3000}],
                 payment_method_id=sale_method(test_db), packaging_kit_id=None, status="PAID", order_date="2026-12-01")
    partner = add_partner(test_db, "Ali", 100)
    report = get_partner_balances(test_db)
    assert (report["has_share_set"], report["unallocated"], report["available"]) == (0, 2_500, 2_500)
    assert balance(test_db, partner)["balance"] == 0 and balance(test_db, partner)["leaving"] == 0
    checks_pass(test_db)


def test_a_month_with_a_loss_is_split_exactly(shop):
    conn = shop["conn"]
    add_expense(conn, add_expense_category(conn, "Rent"), 7_501, expense_date="2026-12-02")
    azar = get_distributable_by_month(conn)["months"][-1]["distributable_profit"]
    assert azar == -5_001
    ali, sara = (get_partner_detail(conn, p)["months"][-1]["earned"] for p in (shop["ali"], shop["sara"]))
    assert ali + sara == azar and (ali, sara) == (-3_001, -2_000)
    checks_pass(conn)


# ------------------------------------------------------------------ withdrawals and deposits


def test_withdrawals_deposits_and_an_advance(shop):
    conn, ali = shop["conn"], shop["ali"]
    out = record_partner_movement(conn, ali, "WITHDRAWAL", 12_000, "2026-11-01", note="rent")
    assert balance(conn, ali)["balance"] == -1_500  # an advance
    record_partner_movement(conn, ali, "DEPOSIT", 2_000, "2026-12-01")
    mine = balance(conn, ali)
    assert (mine["withdrawn"], mine["deposited"], mine["balance"]) == (12_000, 2_000, 500)
    assert paid_out_through(conn, "2026-11-30") == 12_000 and paid_out_through(conn, "2026-12-08") == 10_000
    update_partner_movement(conn, out, amount=1_000, clear_note=True)
    assert balance(conn, ali)["balance"] == 11_500
    assert [m for m in list_partner_movements(conn, ali) if m["id"] == out][0]["note"] is None
    delete_partner_movement(conn, out)
    assert balance(conn, ali)["balance"] == 12_500
    checks_pass(conn)


def test_the_movement_rules(shop):
    conn, ali = shop["conn"], shop["ali"]
    refused(ErrorCode.DATE_IN_FUTURE, record_partner_movement, conn, ali, "WITHDRAWAL", 1, "2026-12-09")
    for amount in (0, -1):
        with pytest.raises(ValidationError):
            record_partner_movement(conn, ali, "WITHDRAWAL", amount, "2026-12-01")
    with pytest.raises(ValidationError):
        record_partner_movement(conn, ali, "LOAN", 1, "2026-12-01")
    with pytest.raises(NotFoundError):
        record_partner_movement(conn, 999, "WITHDRAWAL", 1, "2026-12-01")


def test_a_withdrawal_belongs_to_the_local_month_of_its_moment(shop):
    conn, ali = shop["conn"], shop["ali"]
    record_partner_movement(conn, ali, "WITHDRAWAL", 100, "2026-11-21 23:59")  # 30 Aban
    record_partner_movement(conn, ali, "WITHDRAWAL", 200, "2026-11-22 00:00")  # 1 Azar
    months = {m["jalali_month"]: m for m in get_partner_detail(conn, ali)["months"]}
    assert (months[8]["withdrawn"], months[9]["withdrawn"]) == (100, 200)
    assert paid_out_through(conn, "2026-11-21") == 100


def test_a_movement_before_any_sale_still_gets_its_month(shop):
    conn, ali = shop["conn"], shop["ali"]
    record_partner_movement(conn, ali, "DEPOSIT", 50_000, "2025-03-20")  # 30 Esfand 1403 (a leap year)
    months = get_partner_detail(conn, ali)["months"]
    assert (months[0]["jalali_year"], months[0]["jalali_month"], months[0]["deposited"]) == (1403, 12, 50_000)
    assert months[-1]["balance"] == balance(conn, ali)["balance"] == 10_500 + 50_000
    checks_pass(conn)


def test_the_preview_warns_about_an_advance_and_never_writes(shop):
    conn, ali = shop["conn"], shop["ali"]  # balance 10 500
    assert preview_partner_movement(conn, ali, "WITHDRAWAL", 10_500)["makes_or_deepens_advance"] == 0
    over = preview_partner_movement(conn, ali, "WITHDRAWAL", 12_000)
    assert over == {"balance_before": 10_500, "balance_after": -1_500, "advance_after": 1_500, "makes_or_deepens_advance": 1}
    first = record_partner_movement(conn, ali, "WITHDRAWAL", 12_000, "2026-12-01")
    deeper = preview_partner_movement(conn, ali, "WITHDRAWAL", 500)
    assert (deeper["balance_before"], deeper["balance_after"], deeper["makes_or_deepens_advance"]) == (-1_500, -2_000, 1)
    assert preview_partner_movement(conn, ali, "DEPOSIT", 500)["makes_or_deepens_advance"] == 0  # it lowers the advance
    edit = preview_partner_movement(conn, ali, "WITHDRAWAL", 1_000, exclude_movement_id=first)
    assert (edit["balance_before"], edit["balance_after"]) == (10_500, 9_500)
    assert len(list_partner_movements(conn)) == 1


def test_a_movement_from_an_old_payout_is_read_only(shop):
    conn = shop["conn"]
    distribution = old_payout(conn, "2026-09-23", "2026-10-22", 1_000, distribution_date="2026-11-14 20:30:00")
    movement = list_partner_movements(conn)[0]
    assert (movement["from_payout"], movement["day"]) == (1, "2026-11-15")
    details = refused(ErrorCode.PARTNER_MOVEMENT_FROM_PAYOUT, delete_partner_movement, conn, movement["id"])
    assert details == {"movement_id": movement["id"], "distribution_id": distribution}
    refused(ErrorCode.PARTNER_MOVEMENT_FROM_PAYOUT, update_partner_movement, conn, movement["id"], amount=1)
    checks_pass(conn)


# ------------------------------------------------------------------ closings


def test_a_closing_stores_the_preview_locks_its_days_and_shows_the_change(shop):
    conn = shop["conn"]
    rent = add_expense_category(conn, "Rent")
    expense = add_expense(conn, rent, 1_000, expense_date="2026-10-02")
    preview = preview_closing(conn, "2026-10-22")
    assert preview == {"period_start": "2026-10-01", "period_end": "2026-10-22", "net_profit": 9_000,
                       "distributable_profit": 9_000}
    closing_id = close_period(conn, "2026-10-22", note="Mehr")
    listed = list_closings(conn)[0]
    assert (listed["net_profit_at_closing"], listed["distributable_at_closing"], listed["change_since_closing"],
            listed["can_reopen"]) == (9_000, 9_000, 0, 1)
    assert refused(ErrorCode.PERIOD_CLOSED, update_expense, conn, expense, amount=2_000) == {
        "closing_id": closing_id, "period_end": "2026-10-22", "date": "2026-10-02"}
    add_expense(conn, rent, 500, expense_date="2026-10-03")  # recording is not refused: the change shows
    listed = list_closings(conn)[0]
    assert (listed["change_since_closing"], listed["distributable_change"]) == (-500, -500)
    checks_pass(conn)


def test_closings_follow_each_other_and_only_the_latest_reopens(shop):
    conn = shop["conn"]
    first = close_period(conn, "2026-10-22")
    assert refused(ErrorCode.CLOSING_NOT_AFTER_LAST, close_period, conn, "2026-10-22") == {"period_end": "2026-10-22"}
    refused(ErrorCode.DATE_IN_FUTURE, close_period, conn, "2026-12-09")
    second = close_period(conn, "2026-11-21")
    assert preview_closing(conn, "2026-12-08")["period_start"] == "2026-11-22"
    assert refused(ErrorCode.CLOSING_NOT_LATEST, reopen_closing, conn, first) == {"closing_id": first, "latest_id": second}
    reopen_closing(conn, second, note="wrong day")
    assert latest_closing(conn) == {"id": first, "period_end": "2026-10-22"}
    refused(ErrorCode.CLOSING_ALREADY_REOPENED, reopen_closing, conn, second)
    again = close_period(conn, "2026-11-21")
    listed = {c["id"]: c for c in list_closings(conn)}
    assert listed[second]["reopened_at"] and listed[second]["reopen_note"] == "wrong day"
    assert listed[again]["period_start"] == "2026-10-23" and listed[again]["can_reopen"] == 1
    checks_pass(conn)


def test_a_closing_with_no_activity_before_it_covers_its_end_day(test_db):
    assert preview_closing(test_db, "2026-01-31")["period_start"] == "2026-01-31"


# ------------------------------------------------------------------ integrity check p


def test_check_p_names_a_broken_share_set(shop):
    conn = shop["conn"]
    conn.execute("UPDATE partner_share_lines SET basis_points = 5000 WHERE partner_id = ?", (shop["ali"],))
    result = next(r for r in run_checks(conn, 19) if r.key == "p")
    assert result.status == "FAIL"
    assert any(row.table == "partner_share_sets" for row in result.fails)


# ------------------------------------------------------------------ API


def test_the_api(shop, monkeypatch):
    conn, ali, sara = shop["conn"], shop["ali"], shop["sara"]
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    monkeypatch.setenv("REBEL_DB", path)
    client = TestClient(app)

    report = client.get("/partners/balances").json()
    assert report["available"] == 17_500 and [p["name"] for p in report["partners"]] == ["Ali", "Sara"]
    body = {"partner_id": ali, "kind": "WITHDRAWAL", "amount": 20_000, "movement_date": "2026-12-01"}
    preview = client.post("/partner-movements/preview", json={k: v for k, v in body.items() if k != "movement_date"}).json()
    assert preview["makes_or_deepens_advance"] == 1 and preview["balance_after"] == -9_500
    created = client.post("/partner-movements", json=body)
    assert created.status_code == 201
    movement = created.json()
    patched = client.patch(f"/partner-movements/{movement['id']}", json={"amount": 100}).json()
    assert (patched["amount"], patched["note"]) == (100, None)
    assert client.get(f"/partners/{ali}/ledger").json()["balance"] == 10_400
    assert client.get("/partner-movements", params={"partner_id": sara}).json() == []
    assert client.delete(f"/partner-movements/{movement['id']}").status_code == 204

    saved = client.post("/partner-shares", json={"jalali_year": 1405, "jalali_month": 9,
                                                 "lines": [{"partner_id": ali, "basis_points": 10000}]})
    assert saved.status_code == 201 and saved.json()["current_set_id"] == saved.json()["sets"][-1]["id"]
    assert client.post("/partner-shares", json={"jalali_year": 1405, "jalali_month": 9, "lines": []}).json()[
        "error"]["code"] == "SHARE_SUM"
    assert client.post(f"/partners/{ali}/deactivate").json()["error"]["code"] == "PARTNER_HAS_SHARE"
    assert client.delete(f"/partner-shares/{saved.json()['current_set_id']}").status_code == 200

    assert client.post("/closings/preview", json={"period_end": "2026-10-22"}).json()["net_profit"] == 10_000
    closing = client.post("/closings", json={"period_end": "2026-10-22"})
    assert closing.status_code == 201 and closing.json()["can_reopen"] == 1
    assert client.get("/closings").json()[0]["id"] == closing.json()["id"]
    reopened = client.post(f"/closings/{closing.json()['id']}/reopen", json={})
    assert reopened.status_code == 200 and reopened.json()["reopened_at"]
