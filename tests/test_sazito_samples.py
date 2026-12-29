"""tools/sazito_samples: nothing personal and no key reaches the disk, and only GET is ever sent. Fictional data only."""

import copy
import json
import urllib.request

import pytest

from tools.sazito_samples import __main__ as samples

KEY = "test-key-not-real-0000"
PERSON = ["Nobody", "Fictional", "+989120000000", "nobody@example.com", "1 Example Street", "1234567890", "35.123456", "51.654321",
          "abcdefabcdefabcdefabcdefabcdefab", "call me before", "6037000000000000", "RF-778899"]


def order(number=1, code="digipay", sub="BNPL_XPAY", discount=None, raw=1000, price=1000):
    user = {"id": 28, "email": PERSON[3], "mobile_phone": PERSON[2], "first_name": PERSON[0], "last_name": PERSON[1], "birth_date": "1990-01-01"}
    payment = {"payment_status": "approved", "payment_amount": price, "payment_identifier": PERSON[8], "card_number": PERSON[10],
               "payment_type": {"id": 4, "title": code, "title_fa": "پرداخت", "reference_code": code}, "payment_sub_type": sub,
               "gateway": {"plan": "BNPL_1PAY", "payer": PERSON[0] + " " + PERSON[1]}}
    return {
        "id": number, "order_identifier": PERSON[8], "order_number": f"OR{number:010}", "status": "started", "user": user, "note": PERSON[9],
        "created_at": "2026-12-01T10:00:00Z", "metadata": {"tracking_data": {"list": [{"title": PERSON[0]}]}},
        "invoice": {
            "net_total": price, "final_total": price, "discount_total": 0, "shipping_total": 0, "vat": 0, "user": user, "user_comment": PERSON[9],
            "shipping_address": {**user, "address": PERSON[4], "postal_code": PERSON[5], "latitude": 35.123456, "longitude": 51.654321,
                                 "city": {"id": 3, "name": "تبریز"}, "region": {"id": 1, "name": "آذربایجان شرقی"}},
            "discount_usages": [{"discount_code": {"code": discount}}] if discount else [],
            "invoice_items": [{"name": "Shirt", "no_of_items": 1, "single_item_price": price, "single_item_raw_price": raw,
                               "product_variant": {"id": 9, "sku": "S-9"}, "form_attributes": {"engraving": PERSON[0]}}],
            "shipping_items": [{"rate": {"name": "پست", "price": 180000}}],
            "receipts": [{"receipt_ref": PERSON[11], "receipt_amount": price, "payment": payment}],
        },
    }


ORDERS = [order(1), order(2, "zarinpal", ""), order(3, "cardtocardpayment", "advancedcardtocard"), order(4, "zarinpal", "", discount="WELCOME"),
          order(5, "zarinpal", "", raw=2000)]


def _changed(number, final, paid, adjusted=0, **more):
    """Edited after payment: the lines and the total moved, the payment did not."""
    one = order(number, "zarinpal", "", price=final, raw=0)
    one["invoice"].update(payment_pricing_adjustment_amount=adjusted)
    one["invoice"]["receipts"][0]["payment"]["payment_amount"] = paid
    one.update(has_editions=True, editions=[{"editor": PERSON[0], "reason": PERSON[9], "user": one["user"], "before": {"final_total": paid}}], **more)
    return one


CREDIT = order(6, "zarinpal", "")
CREDIT["invoice"].update(credit_total=100, final_total=900, credit_usage={"type": 1, "status": 2, "amount": 100})
CREDIT["invoice"]["receipts"][0]["payment"]["payment_amount"] = 900
ORDERS += [CREDIT, _changed(7, 1000, 1000), _changed(8, 1500, 1000, adjusted=500), order(9, "zarinpal", "") | {"status": "cancelled"}]


def fake_get(calls, orders=ORDERS):
    def get(path, params):
        calls.append(path)
        page = orders if params["page_number"] == 1 else []
        return {"result": {"orders": copy.deepcopy(page), "total_count": len(orders), "seen_count": 0, "not_seen_count": len(orders)}}
    return get


def test_what_is_written_holds_no_person_and_no_key(tmp_path):
    orders, seen = samples.collect(fake_get([]), 3, pause=lambda s: None)
    result = samples.write(tmp_path / "out", orders, seen, KEY)
    assert set(result.values()) == {"saved"}
    written = {f.name: f.read_text(encoding="utf-8") for f in (tmp_path / "out").iterdir()}
    assert set(written) == {f"{kind}.json" for kind in samples.KINDS} | {"summary.json", "changed-7.json", "changed-8.json"}
    for name, text in written.items():
        assert [p for p in PERSON if p in text] == [], name
        assert "1990" not in text and KEY not in text


def test_the_answers_we_need_are_kept():
    saved = samples.scrub(ORDERS[0])
    address, payment = saved["invoice"]["shipping_address"], saved["invoice"]["receipts"][0]["payment"]
    assert address["city"] == {"id": 3, "name": "تبریز"} and address["region"]["name"] == "آذربایجان شرقی"
    assert payment["payment_sub_type"] == "BNPL_XPAY" and payment["gateway"]["plan"] == "BNPL_1PAY"
    assert payment["payment_amount"] == 1000 and saved["invoice"]["invoice_items"][0]["name"] == "Shirt"
    assert samples.scrub({"shipping_address": {"city": "تبریز", "first_name": "x"}}) == {"shipping_address": {"city": "تبریز", "first_name": "<text, 1 characters>"}}


def test_a_field_nobody_listed_is_hidden():
    assert samples.scrub({"brand_new_field": "Nobody", "holder": 9120000000}) == {"brand_new_field": "<text, 6 characters>", "holder": "<number>"}


def test_each_kind_gets_its_own_order():
    assert [o["id"] for o in samples.choose(ORDERS).values()] == [1, 2, 3, 4, 5, 6, 7, 8, 9]


def test_the_summary_answers_the_three_questions():
    counts = samples.summarize(ORDERS)["counts"]
    assert "digipay | پرداخت | sub_type=BNPL_XPAY" in counts["payment"]
    assert any("payment_sub_type: BNPL" in line for line in counts["digipay_type_words"])
    assert counts["shipping_price"] == {"پست = 180000": 9} and counts["city_shape"] == {"{id, name}": 9}


def test_changed_orders_are_compared():
    summary = samples.summarize(ORDERS)
    same, dearer = summary["changed_orders"]
    assert (same["adjustment"], same["adjustment = final - paid"]) == (0, True)
    assert (dearer["paid"], dearer["final_total"], dearer["sum_of_lines"], dearer["adjustment"]) == (1000, 1500, 1500, 500)
    assert dearer["adjustment = final - paid"] and not dearer["adjustment = paid - final"] and not dearer["adjustment = final - parts"]
    assert summary["counts"]["credit_usage"] == {"type=1, status=2, amount same as credit_total": 1}
    assert summary["other"]["final = net - discount - credit + shipping + vat"] == len(ORDERS)


def test_the_key_is_proved_on_the_list_that_can_refuse():
    calls = []
    samples.collect(fake_get(calls), 3, pause=lambda s: None)
    assert calls[0] == "/api/v1/orders/list" and calls[-1] == "/api/v1/orders/list"


def test_a_key_in_the_answer_stops_the_writing(tmp_path):
    bad = order(1)
    bad["third_party_name"] = KEY
    with pytest.raises(samples.Refused):
        samples.write(tmp_path / "out", [bad], {}, KEY)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("text", ["", "abc12", "\x16", "has a space inside", "کلید-نادرست"])
def test_a_broken_key_is_refused_without_showing_it(text):
    with pytest.raises(samples.Refused) as refusal:
        samples.clean_key(text)
    assert not text or text not in str(refusal.value)


def test_domain_and_folder():
    assert samples.clean_domain(" https://www.Example.com/shop ") == "example.com"
    for bad in ("http://example.com", "localhost", "example.com@evil"):
        with pytest.raises(samples.Refused):
            samples.clean_domain(bad)
    with pytest.raises(samples.Refused):
        samples.output_folder(samples.REPO / "data")


def test_only_get_and_no_redirect(monkeypatch):
    sent = []

    class Answer:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"result": {}}'

    class Opener:
        def open(self, request, timeout): sent.append(request); return Answer()

    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: Opener())
    samples.https_get("example.com", KEY)("/api/v1/orders", {"page_number": 1})
    assert sent[0].get_method() == "GET" and sent[0].full_url.startswith("https://example.com/") and KEY not in sent[0].full_url
    assert samples._NoRedirect().redirect_request() is None


def test_without_a_terminal_it_does_not_ask(capsys):
    assert samples.main([]) == 2
    assert "terminal" in capsys.readouterr().out
