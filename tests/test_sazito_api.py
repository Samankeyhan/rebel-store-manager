"""The routes of the inbox and Sazito's webhook (api/routers/sazito.py): a manager decides, a viewer only looks, the token opens one door."""

import json
import os

import pytest
from fastapi.testclient import TestClient

from api import sazito_pull
from api.main import app
from api.sazito_pull import SazitoPuller
from api.serve import create_app
from db.connection import get_connection, init_db
from db.sazito_orders import receive_orders
from tests.fake_sazito import KEY, TOKEN, FakeSazito, days_ago
from tests.login_helpers import browser, error, log_in, make_people
from tests.sazito_shop import NUMBER, PRIVATE, line, raw_order, sazito_shop

HOOK = "/hooks/sazito"


@pytest.fixture
def shop():
    """The client of a manager, and the ids of a shop with one order in the inbox."""
    init_db(os.environ["REBEL_DB"])
    conn = get_connection(os.environ["REBEL_DB"])
    try:
        ids = sazito_shop(conn)
        receive_orders(conn, [raw_order()])
        conn.commit()
    finally:
        conn.close()
    return TestClient(app), ids


@pytest.fixture
def connected(monkeypatch):
    """A puller with the token that is never started: nothing is read, what the API asks of it can be seen."""
    fake = FakeSazito()
    puller = SazitoPuller(os.environ["REBEL_DB"], fake.conf)
    monkeypatch.setattr(sazito_pull, "_puller", puller)
    yield puller
    fake.close()


def _ok(response) -> dict:
    assert response.status_code == 200, response.text
    return response.json()


def _receive(*raws):
    conn = get_connection(os.environ["REBEL_DB"])
    try:
        receive_orders(conn, list(raws))
    finally:
        conn.close()


# ---------------------------------------------------------------- the inbox


def test_from_the_inbox_to_the_order(shop):
    client, ids = shop
    row = _ok(client.get("/sazito/orders"))[0]
    assert (row["order_number"], row["total"], row["units"]) == (NUMBER, 4_800_000, 1)
    assert row["issues"] == [{"code": "PRODUCT_UNMAPPED", "kind": "BLOCK"}]
    variant = _ok(client.get("/sazito/variants"))[0]
    assert variant["suggested_product_id"] == ids["tape"]
    mapped = _ok(client.put("/sazito/variants", json={"choices": [{"variant_id": 901, "product_id": ids["tape"]}]}))
    assert mapped[0]["product_name"] == "Sample Tape"
    order = _ok(client.get("/sazito/orders/501"))
    assert order["draft"]["issues"] == [] and order["snapshot"]["is_paid"] == 1 and type(order["snapshot"]["is_paid"]) is int
    done = _ok(client.post("/sazito/orders/501/confirm", json={"fingerprint": order["fingerprint"], "packaging_kit_id": None}))
    assert done["state"] == "CONFIRMED" and done["draft"] is None
    sale = _ok(client.get(f"/orders/{done['order_id']}"))
    assert sale["order"]["sazito_order_number"] == NUMBER and sale["customer_total"] == 4_800_000
    again = error(client.post("/sazito/orders/501/confirm", json={"fingerprint": order["fingerprint"], "packaging_kit_id": None}), 409)
    assert again["code"] == "SAZITO_ORDER_WRONG_STATE" and again["details"]["order_id"] == done["order_id"]
    assert len(_ok(client.get("/orders"))) == 1


def test_a_sale_price_waits_for_the_managers_reason(shop):
    client, ids = shop
    _receive(raw_order(502, lines=[line(raw=400_000)]))
    _ok(client.put("/sazito/variants", json={"choices": [{"variant_id": 901, "product_id": ids["tape"]}]}))
    order = _ok(client.get("/sazito/orders/502"))
    offered = order["draft"]["suggested_sale_reason_id"]
    assert order["draft"]["issues"] == [{"code": "SALE_REASON", "kind": "CHOOSE"}] and order["draft"]["is_clean"] == 0 and offered is not None
    body = {"fingerprint": order["fingerprint"], "packaging_kit_id": None}
    refused = error(client.post("/sazito/orders/502/confirm", json=body), 409)
    assert (refused["code"], refused["details"]["issues"]) == ("SAZITO_ORDER_BLOCKED", ["SALE_REASON"]) and _ok(client.get("/orders")) == []
    done = _ok(client.post("/sazito/orders/502/confirm", json={**body, "sale_reason_id": offered}))
    assert _ok(client.get(f"/orders/{done['order_id']}"))["items"][0]["discount_reason_id"] == offered


def test_the_packaging_must_be_said_and_nothing_else_of_the_sale_can_be(shop):
    client, _ = shop
    fingerprint = _ok(client.get("/sazito/orders/501"))["fingerprint"]
    for body in ({"fingerprint": fingerprint}, {"fingerprint": fingerprint, "packaging_kit_id": None, "shipping_charge": 0},
                 {"fingerprint": fingerprint, "packaging_kit_id": None, "items": []}, {"packaging_kit_id": None},
                 {"fingerprint": fingerprint, "packaging_kit_id": None, "accept": ["SOMETHING"]}):
        assert client.post("/sazito/orders/501/confirm", json=body).status_code == 422, body
    refused = error(client.post("/sazito/orders/501/confirm", json={"fingerprint": fingerprint, "packaging_kit_id": None}), 409)
    assert (refused["code"], refused["details"]) == ("SAZITO_ORDER_BLOCKED", {"sazito_id": 501, "issues": ["PRODUCT_UNMAPPED"]})


def test_ignore_put_back_and_a_change_afterwards(shop):
    client, _ = shop
    seen = {"fingerprint": _ok(client.get("/sazito/orders/501"))["fingerprint"]}
    assert _ok(client.post("/sazito/orders/501/ignore", json={**seen, "reason": "a test"}))["ignore_reason"] == "a test"
    assert _ok(client.get("/sazito/orders", params={"view": "ignored"}))[0]["state"] == "IGNORED"
    _receive(raw_order(lines=[line(quantity=2)], updated="2026-12-21T10:00:00Z"))
    assert _ok(client.get("/sazito/status"))["attention_count"] == 1
    error(client.post("/sazito/orders/501/mark-handled", json=seen), 409)
    changed = _ok(client.get("/sazito/orders/501"))
    assert {c["field"] for c in changed["changes"]} == {"net", "total", "paid", "lines"}
    assert changed["changes"][-1]["after"][0]["quantity"] == 2
    handled = _ok(client.post("/sazito/orders/501/mark-handled", json={"fingerprint": changed["fingerprint"]}))
    assert handled["needs_attention"] == 0 and handled["changes"] == []
    assert _ok(client.post("/sazito/orders/501/put-back", json={"fingerprint": changed["fingerprint"]}))["state"] == "NEW"


def test_link_to_an_order_that_is_not_there(shop):
    client, _ = shop
    body = {"fingerprint": _ok(client.get("/sazito/orders/501"))["fingerprint"], "order_id": 77}
    error(client.post("/sazito/orders/501/link", json=body), 404)
    error(client.get("/sazito/orders/9"), 404)
    assert client.get("/sazito/orders", params={"view": "everything"}).status_code == 422


def test_the_mappings_of_codes_and_gateways(shop):
    client, ids = shop
    assert {t["code"]: t["payment_method_id"] for t in _ok(client.get("/sazito/payment-types"))}["zarinpalpayment"] == ids["zarinpal"]
    _ok(client.put("/sazito/payment-types", json={"code": "zarinpalpayment", "payment_method_id": None}))
    codes = _ok(client.put("/sazito/discount-codes", json={"code": "test", "reason_id": 1}))
    assert next(c for c in codes if c["code"] == "test")["reason_name"]
    error(client.put("/sazito/discount-codes", json={"code": "nobody", "reason_id": 1}), 404)


# ---------------------------------------------------------------- the connection


def test_the_settings_and_the_status_without_a_connection(shop):
    client, _ = shop
    status = _ok(client.get("/sazito/status"))
    assert (status["is_set_up"], status["webhook_ready"], status["next_read_in_seconds"], status["new_count"]) == (0, 0, None, 1)
    assert error(client.post("/sazito/pull"), 409)["details"] == {"reason": "not_set_up"}
    assert _ok(client.patch("/sazito/settings", json={"import_from": "2026-12-30 09:00"}))["import_from"] == "2026-12-30 05:30:00"
    kept = _ok(client.patch("/sazito/settings", json={"sale_suggestion_id": None}))
    assert kept["import_from"] == "2026-12-30 05:30:00" and kept["sale_suggestion_id"] is None
    assert client.patch("/sazito/settings", json={"import_from": "tomorrow"}).status_code == 422
    assert client.patch("/sazito/settings", json={"last_error": None}).status_code == 422


def test_reading_now(shop, connected):
    client, _ = shop
    assert _ok(client.post("/sazito/pull"))["running"] == 1
    assert connected._asked and connected._wake.is_set()
    connected._asked = False
    refused = client.post("/sazito/pull")
    assert error(refused, 409)["code"] == "SAZITO_PULL_TOO_SOON" and 0 < int(refused.headers["retry-after"]) <= 31
    client.patch("/sazito/settings", json={"import_from": None})
    assert error(client.post("/sazito/pull"), 409)["details"] == {"reason": "no_start"}


def test_no_answer_holds_a_secret_or_an_address(shop, connected):
    client, _ = shop
    text = "".join(client.get(p).text for p in ("/sazito/status", "/sazito/orders", "/sazito/orders/501", "/openapi.json"))
    assert [s for s in (*PRIVATE, KEY, TOKEN, "127.0.0.1") if s in text] == []


# ---------------------------------------------------------------- who may


@pytest.mark.real_login
def test_a_viewer_sees_the_inbox_and_can_do_nothing(connected):
    path = make_people(("amir", "MANAGER"), ("sara", "VIEWER"))
    conn = get_connection(path)
    ids = sazito_shop(conn)
    receive_orders(conn, [raw_order()])
    conn.close()
    viewer = log_in(browser(app), "sara")
    fingerprint = _ok(viewer.get("/sazito/orders/501"))["fingerprint"]
    for read in ("/sazito/status", "/sazito/orders", "/sazito/variants", "/sazito/discount-codes", "/sazito/payment-types"):
        _ok(viewer.get(read))
    seen = {"fingerprint": fingerprint}
    writes = [
        ("POST", "/sazito/pull", None), ("PATCH", "/sazito/settings", {"import_from": None}),
        ("POST", "/sazito/orders/501/confirm", {**seen, "packaging_kit_id": None}), ("POST", "/sazito/orders/501/link", {**seen, "order_id": 1}),
        ("POST", "/sazito/orders/501/ignore", {**seen, "reason": "x"}), ("POST", "/sazito/orders/501/put-back", seen),
        ("POST", "/sazito/orders/501/mark-handled", seen),
        ("PUT", "/sazito/variants", {"choices": [{"variant_id": 901, "product_id": ids["tape"]}]}),
        ("PUT", "/sazito/discount-codes", {"code": "test", "reason_id": 1}),
        ("PUT", "/sazito/payment-types", {"code": "zarinpalpayment", "payment_method_id": None}),
    ]
    for method, url, body in writes:
        assert error(viewer.request(method, url, json=body), 403)["code"] == "ROLE_NOT_ALLOWED", url
    assert not connected._asked and _ok(viewer.get("/sazito/orders/501"))["state"] == "NEW"
    manager = log_in(browser(app), "amir")
    _ok(manager.post("/sazito/orders/501/ignore", json={**seen, "reason": "x"}))
    assert _ok(manager.get("/sazito/orders/501"))["decided_by"] == "amir"


# ---------------------------------------------------------------- the webhook


def _event(**entity) -> dict:
    return {"id": "e1", "event_name": "shop:sazito_shop:order:update", "store_id": 1, "entity": {"id": 77, "order_identifier": "x", **entity}}


@pytest.mark.real_login
def test_the_right_token_names_an_order_and_learns_nothing(connected):
    make_people(("amir", "MANAGER"))
    sazito = TestClient(app)  # no cookie, no Origin, no version: a program
    answer = sazito.post(HOOK, json=_event(), headers={"Webhook-Token": TOKEN, "Idempotency-Key": "d1"})
    assert (answer.status_code, answer.json()) == (200, {"status": "ok"}) and "set-cookie" not in answer.headers
    assert connected._announced == {77} and connected._wake.is_set()
    sazito.post(HOOK, json=_event(), headers={"Webhook-Token": TOKEN, "Idempotency-Key": "d1"})
    assert connected._announced == {77}  # sent again: the same
    assert sazito.get("/sazito/orders", headers={"Webhook-Token": TOKEN}).status_code == 401  # it opens nothing else


@pytest.mark.real_login
@pytest.mark.parametrize("token", [None, "", "wrong", TOKEN[:-1], TOKEN + "0", TOKEN.upper(), "\u00e9" * 20])
def test_any_other_token_is_refused_and_wakes_nobody(connected, token):
    make_people(("amir", "MANAGER"))
    headers = {} if token is None else {"Webhook-Token": token.encode("latin-1")}
    refused = error(TestClient(app).post(HOOK, json=_event(), headers=headers), 401)
    assert refused["code"] == "AUTH_REQUIRED" and not connected._webhook_came and connected._announced == set()


@pytest.mark.real_login
def test_a_login_does_not_replace_the_token_and_nobody_gets_in_without_one_set_up(monkeypatch):
    make_people(("amir", "MANAGER"))
    manager = log_in(browser(app), "amir")
    error(manager.post(HOOK, json=_event()), 401)
    fake = FakeSazito()
    try:
        from api.sazito_client import Conf

        monkeypatch.setattr(sazito_pull, "_puller", SazitoPuller(os.environ["REBEL_DB"], Conf(fake.conf.base, KEY, None)))
        for token in ("", "None", TOKEN):
            error(TestClient(app).post(HOOK, json=_event(), headers={"Webhook-Token": token}), 401)
    finally:
        fake.close()


@pytest.mark.parametrize("body", [
    b"", b"nonsense", b"[]", b"[" * 50_000, json.dumps({"entity": None}).encode(), json.dumps({"entity": {"id": 77}}).encode(),
    json.dumps(_event(id="77")).encode(), json.dumps(_event(id=-1)).encode(), json.dumps(_event(id=10**30)).encode(),
    json.dumps(_event(id=True)).encode(), b"x" * 3_000_000,
], ids=lambda body: str(body[:20]))
def test_whatever_the_body_is_it_is_taken_and_names_no_order(connected, body):
    answer = TestClient(app).post(HOOK, content=body, headers={"Webhook-Token": TOKEN})
    assert answer.status_code == 200 and connected._webhook_came and connected._announced == set()


@pytest.mark.real_login
def test_the_webhook_on_the_server_answers_only_at_its_own_address(connected, monkeypatch, tmp_path):
    monkeypatch.setenv("REBEL_PUBLIC_URL", "https://panel.example.ir")
    make_people(("amir", "MANAGER"))
    whole = create_app(tmp_path / "missing")
    headers = {"Webhook-Token": TOKEN, "X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https"}
    right = TestClient(whole, base_url="https://panel.example.ir")
    assert right.post("/api/hooks/sazito", json=_event(), headers=headers).status_code == 200
    assert right.post("/api/hooks/sazito/", json=_event(), headers=headers, follow_redirects=False).status_code == 403
    assert right.get("/api/hooks/sazito", headers=headers).status_code == 401
    assert TestClient(whole, base_url="https://other.example").post("/api/hooks/sazito", json=_event(), headers=headers).status_code == 403


def test_the_whole_way_from_the_webhook_to_the_inbox(tmp_path, monkeypatch):
    """The real app: settings from the folder systemd would give, its own thread, the fake Sazito."""
    fake = FakeSazito()
    monkeypatch.setattr(sazito_pull, "read_conf", lambda: fake.conf)
    monkeypatch.setattr(sazito_pull, "GATHER_SECONDS", 0)
    monkeypatch.setenv("REBEL_INTEGRITY_DELAY_SECONDS", "600")
    fake.orders = [raw_order(77, created=days_ago(1))]
    try:
        with TestClient(app) as client:
            _ok(client.patch("/sazito/settings", json={"import_from": "2026-12-01"}))
            _ok(client.post(HOOK, json=_event(), headers={"Webhook-Token": TOKEN}))
            import time

            deadline = time.monotonic() + 15
            while not _ok(client.get("/sazito/orders")) and time.monotonic() < deadline:
                time.sleep(0.05)
            assert [o["sazito_id"] for o in _ok(client.get("/sazito/orders"))] == [77]
            status = _ok(client.get("/sazito/status"))
            assert status["is_set_up"] == status["webhook_ready"] == 1 and status["last_webhook_at"] and status["last_error"] is None
        assert sazito_pull._puller is None and {m for m, _, _ in fake.requests} == {"GET"}
    finally:
        fake.close()
