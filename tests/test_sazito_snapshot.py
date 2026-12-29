"""db/sazito_snapshot.py: what is kept of an order Sazito sent, in Rial, and what counts as a change. Fictional data only."""

import copy

import pytest

from db.currency import toman_to_rial
from db.errors import ValidationError
from db.sazito_snapshot import adds_up, changes, dump, fingerprint, read_order
from db.timeutil import local_minute, moment_from_iso
from tests.sazito_shop import PRIVATE, line, raw_order


def test_the_amounts_are_rial_and_the_phone_is_local():
    snapshot = read_order(raw_order(lines=[line(price=300_000, quantity=2), line(902, 450_000, raw=600_000)], code="First", discount=50_000,
                                    credit=20_000, comment="  please  wrap it "))
    assert (snapshot["net"], snapshot["discount"], snapshot["credit"], snapshot["shipping"], snapshot["total"], snapshot["paid"]) == (
        10_500_000, 500_000, 200_000, 1_800_000, 11_600_000, 11_600_000)
    assert [(l["price"], l["raw_price"], l["quantity"], l["total"]) for l in snapshot["lines"]] == [
        (3_000_000, 3_000_000, 2, 6_000_000), (4_500_000, 6_000_000, 1, 4_500_000)]
    assert snapshot["placed_at"] == "2026-12-20 09:15:20" and snapshot["phone"] == "09120000000"
    assert (snapshot["customer_name"], snapshot["city"], snapshot["province"]) == ("Nobody Fictional", "تبریز", "آذربایجان شرقی")
    assert snapshot["codes"] == ["First"] and snapshot["comment"] == "please wrap it" and snapshot["is_paid"] and adds_up(snapshot)


def test_nothing_private_is_kept():
    text = dump(read_order(raw_order()))
    assert [value for value in PRIVATE if value in text] == []


def test_totals_that_do_not_add_up_are_seen():
    for change in ({"final_total": 1}, {"net_total": 1}, {"coupon_total": 5}, {"invoice_items": []}):
        assert not adds_up(read_order(raw_order(**change))), change


@pytest.mark.parametrize("path, value", [
    (("id",), None), (("id",), 10**19), (("order_number",), " "), (("created_at",), "yesterday"), (("created_at",), "2026-12-20T09:15:20"),
    (("invoice", "final_total"), 1.5), (("invoice", "final_total"), "480000"), (("invoice", "net_total"), -1), (("invoice", "vat"), True),
    (("invoice", "invoice_items", 0, "no_of_items"), 0), (("invoice", "payment_pricing_adjustment_amount"), "5"),
])
def test_an_order_that_cannot_be_read_names_the_field_and_no_value(path, value):
    raw = raw_order()
    target = raw
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    with pytest.raises(ValidationError) as caught:
        read_order(raw)
    assert caught.value.field == f"order.{path[-1]}" and "Nobody" not in str(caught.value)


@pytest.mark.parametrize("raw", [None, [], "x", {}])
def test_something_that_is_no_order_is_refused(raw):
    with pytest.raises(ValidationError):
        read_order(raw)


def test_a_payment_that_waits_for_approval_is_not_paid():
    assert not read_order(raw_order(payment_status="waiting_for_approval"))["is_paid"]
    assert read_order(raw_order(payment_status="approved"))["is_paid"]
    assert not read_order(raw_order(receipts=[]))["is_paid"]


def test_a_shipping_status_or_a_title_is_no_change_but_a_line_is():
    one = raw_order()
    base = read_order(one)
    shipped = copy.deepcopy(one) | {"status": "shipped", "updated_at": "2026-12-22T10:00:00Z", "note": "sent"}
    shipped["invoice"]["invoice_items"][0]["name"] = "Renamed"
    assert fingerprint(read_order(shipped)) == fingerprint(base) and changes(base, read_order(shipped)) == []
    more = read_order(raw_order(lines=[line(quantity=2)], paid=480_000))
    assert fingerprint(more) != fingerprint(base)
    assert [c["field"] for c in changes(base, more)] == ["net", "total", "lines"]
    cancelled = read_order(raw_order(status="cancelled"))
    assert [c["field"] for c in changes(base, cancelled)] == ["is_cancelled"]


def test_the_order_of_the_lines_is_no_change():
    a, b = line(901), line(902)
    assert fingerprint(read_order(raw_order(lines=[a, b]))) == fingerprint(read_order(raw_order(lines=[b, a])))


def test_moments_and_toman():
    assert moment_from_iso("2026-12-20T13:15:20.99+03:30") == "2026-12-20 09:45:20"
    assert local_minute("2026-12-20 21:00:59") == "2026-12-21 00:30"
    assert toman_to_rial(480_000) == 4_800_000
    for wrong in (1.5, "1", True, None):
        with pytest.raises(TypeError):
            toman_to_rial(wrong)
