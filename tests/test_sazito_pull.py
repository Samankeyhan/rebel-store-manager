"""api/sazito_pull.py: when Sazito is read, how it waits after a failure, and that nothing comes in before the start moment."""

import json
import logging
import os
import time

import pytest

from api import sazito_pull
from api.sazito_pull import SazitoPuller
from api.sazito_client import SazitoClient
from db.connection import get_connection, init_db
from db.errors import ConflictError, ErrorCode
from db.sazito_mapping import get_link, set_link_settings
from db.sazito_orders import list_sazito_orders
from db.timeutil import local_minute, now_utc
from tests.fake_sazito import KEY, TOKEN, FakeSazito, days_ago
from tests.sazito_shop import PRIVATE, line, raw_order


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def fake():
    server = FakeSazito()
    yield server
    server.close()


@pytest.fixture
def path():
    init_db(os.environ["REBEL_DB"])
    return os.environ["REBEL_DB"]


@pytest.fixture
def conn(path):
    connection = get_connection(path)
    yield connection
    connection.close()


@pytest.fixture
def puller(fake, path, conn, monkeypatch):
    """Turned by hand, with a clock of its own; the start moment is long ago and tonight's long read is done."""
    monkeypatch.setattr("api.sazito_client.PAUSE_SECONDS", 0)
    set_link_settings(conn, import_from="2026-01-01")
    one = SazitoPuller(path, fake.conf, clock=Clock())
    one._night_done = local_minute(now_utc(), conn)[:10]
    return one


def _go(puller, seconds: float) -> None:
    puller._clock.now += seconds
    puller.turn()


def _ids(conn, view="new"):
    return sorted(o["sazito_id"] for o in list_sazito_orders(conn, view))


# ---------------------------------------------------------------- the start moment


@pytest.mark.parametrize("start", [None, "2099-01-01"])
def test_nothing_is_even_asked_before_the_start_moment(puller, fake, conn, start):
    set_link_settings(conn, import_from=start)
    fake.orders = [raw_order(1, created=days_ago(0.1))]
    _go(puller, 30)
    puller.announce(1)
    _go(puller, 1)
    assert fake.requests == [] and _ids(conn) == [] and get_link(conn)["last_webhook_at"] is not None


def test_an_order_from_before_the_start_never_comes_in(puller, fake, conn):
    set_link_settings(conn, import_from=local_minute(days_ago(1)[:19].replace("T", " "), conn))
    fake.orders, fake.ignores_dates = [raw_order(1, created=days_ago(2)), raw_order(2, created=days_ago(0.5))], True
    _go(puller, 30)
    puller.announce(1)  # not by the webhook either
    _go(puller, 1)
    assert _ids(conn) == [2]


def test_the_question_itself_starts_at_the_start_moment(puller, fake, conn):
    set_link_settings(conn, import_from=local_minute(days_ago(1)[:19].replace("T", " "), conn))
    _go(puller, 30)
    assert days_ago(1.01) < fake.filters(0)["start_date"] <= days_ago(0.99)


# ---------------------------------------------------------------- how often


def test_three_days_every_ten_minutes(puller, fake, conn):
    fake.orders = [raw_order(1, created=days_ago(2)), raw_order(2, created=days_ago(4))]
    _go(puller, 30)
    assert _ids(conn) == [1] and days_ago(3.01) < fake.filters()["start_date"] < days_ago(2.99)
    assert puller.state()["next_read_in_seconds"] == 600 and get_link(conn)["last_read_at"] is not None
    _go(puller, 599)
    assert len(fake.requests) == 1
    _go(puller, 1)
    assert len(fake.requests) == 2


def test_forty_five_days_once_a_night(puller, fake, conn, monkeypatch):
    fake.orders = [raw_order(1, created=days_ago(40)), raw_order(2, created=days_ago(50))]
    night = [None]
    monkeypatch.setattr(sazito_pull, "local_minute", lambda moment, conn=None: night[0])
    puller._night_done = "2026-12-29"
    for now, asked in (("2026-12-30 02:59", 3), ("2026-12-30 03:01", 45), ("2026-12-30 03:11", 3), ("2026-12-31 04:00", 45)):
        night[0] = now
        _go(puller, 600)
        since = [f for f in (fake.filters(n) for n, p in enumerate(fake.paths()) if p == "/api/v1/orders")][-1]["start_date"]
        assert days_ago(asked + 0.01) < since < days_ago(asked - 0.01), now
    assert _ids(conn) == [1]


def test_the_long_read_is_made_up_for_at_the_next_start(puller, fake, conn):
    puller._night_done = None
    fake.orders = [raw_order(1, created=days_ago(40))]
    _go(puller, 30)
    assert _ids(conn) == [1]


def test_an_edited_order_is_found_without_a_webhook(puller, fake, conn):
    fake.orders = [raw_order(1, created=days_ago(1), updated=days_ago(1))]
    _go(puller, 30)
    fake.orders = [raw_order(1, created=days_ago(1), updated=days_ago(0.1), lines=[line(quantity=3)])]
    _go(puller, 600)
    assert list_sazito_orders(conn)[0]["units"] == 3


# ---------------------------------------------------------------- the webhook


def test_a_named_order_is_read_by_its_id_alone(puller, fake, conn):
    fake.orders = [raw_order(n, created=days_ago(20)) for n in range(1, 6)]
    puller.announce(3)
    puller.announce(3)
    _go(puller, 1)
    assert _ids(conn) == [3] and [fake.filters(n) for n in range(len(fake.requests))] == [{"ids": "3"}]
    assert conn.execute("SELECT announced_at FROM sazito_orders").fetchone()[0] and get_link(conn)["last_webhook_at"]
    _go(puller, 1)
    assert len(fake.requests) == 1


def test_a_flood_of_events_is_bounded(puller, fake):
    for number in range(1, 1000):
        puller.announce(number)
    fake.orders = [raw_order(n, created=days_ago(20)) for n in range(1, 1000)]
    _go(puller, 1)
    assert len(fake.requests) == sazito_pull.MOST_ANNOUNCED / sazito_pull.IDS_AT_ONCE == 4


def test_an_order_named_while_sazito_fails_is_read_later(puller, fake, conn):
    fake.orders = [raw_order(3, created=days_ago(20))]
    fake.failures = [(500, {}, b"")]
    puller.announce(3)
    _go(puller, 1)
    assert _ids(conn) == [] and get_link(conn)["last_error"] == "HTTP_500"
    _go(puller, 600)
    assert _ids(conn) == [3] and get_link(conn)["last_error"] is None


def test_all_reads_together_keep_to_the_share_of_a_minute(fake, path, conn, puller):
    """The nightly read, webhook calls and «دریافت الآن», all at once: one client counts them all, and what must wait is still read."""
    clock, sent, answer = puller._clock, [], fake._answer

    def counted(handler):
        sent.append(clock.now)
        answer(handler)

    fake._answer = counted
    puller._client = SazitoClient(fake.conf, wait=lambda s: setattr(clock, "now", clock.now + s), clock=clock)
    fake.orders = [raw_order(n, created=days_ago(1 + n / 1000)) for n in range(1, 1301)]
    puller._night_done = None
    for turn in range(12):
        for number in range(1, 200):
            puller.announce(number + turn)
        puller._asked_at = None
        puller.ask()
        puller.turn()
        clock.now += 1
    assert len(sent) > 60 and len(_ids(conn)) == 1300
    assert max(sum(1 for t in sent if start <= t < start + 60) for start in sent) <= 20


def test_a_stop_while_a_read_waits_for_its_turn_is_no_failure(puller, fake, conn):
    puller._client = SazitoClient(fake.conf, wait=lambda s: True, clock=puller._clock)
    for _ in range(20):
        puller._client.check_key()
    puller.announce(3)
    _go(puller, 30)
    assert len(fake.requests) == 20 and get_link(conn)["last_error"] is None and get_link(conn)["last_read_at"] is None


def test_an_id_filter_that_is_ignored_does_not_read_the_whole_shop(puller, fake):
    fake.orders = [raw_order(n, created=days_ago(20)) for n in range(1, 101)]
    pages = fake._orders
    fake._orders = lambda path, query, ok: pages(path, {**query, "filters": "[]"}, ok)
    puller.announce(3)
    _go(puller, 1)
    assert len(fake.requests) == 1


def test_an_order_named_again_while_it_is_read_is_read_again(puller, fake, conn, monkeypatch):
    fake.orders = [raw_order(3, created=days_ago(20))]
    puller.announce(3)
    real = sazito_pull.receive_orders

    def receive(*args, **more):
        puller.announce(3)
        monkeypatch.setattr(sazito_pull, "receive_orders", real)
        return real(*args, **more)

    monkeypatch.setattr(sazito_pull, "receive_orders", receive)
    _go(puller, 1)
    assert puller._announced == {3}
    _go(puller, 1)
    assert len(fake.requests) == 2 and puller._announced == set()


# ---------------------------------------------------------------- failures


def test_it_waits_longer_after_each_failure_and_starts_over_after_a_good_read(puller, fake, conn):
    _go(puller, 30)
    good = get_link(conn)["last_read_at"]
    waits = []
    for _ in range(5):
        fake.failures = [(500, {}, b"")]
        _go(puller, puller.state()["next_read_in_seconds"])
        waits.append(puller.state()["next_read_in_seconds"])
        before = len(fake.requests)
        puller.announce(1)
        _go(puller, 5)  # a webhook does not shorten the wait
        assert len(fake.requests) == before
        puller._clock.now -= 5
    assert waits == [600, 1200, 2400, 3600, 3600]
    assert (get_link(conn)["last_error"], get_link(conn)["last_read_at"]) == ("HTTP_500", good)
    _go(puller, 3600)
    assert get_link(conn)["last_error"] is None and puller.state()["next_read_in_seconds"] == 600


@pytest.mark.parametrize("header, wait, blocked", [({"Retry-After": "1800"}, 1800, 1800), ({"Retry-After": "5"}, 600, 60), ({}, 600, 60),
                                                   ({"Retry-After": "9999999"}, 21600, 21600)])
def test_a_429_is_obeyed_by_everyone(puller, fake, header, wait, blocked):
    fake.failures = [(429, header, b"")]
    _go(puller, 30)
    assert puller.state()["next_read_in_seconds"] == wait and len(fake.requests) == 1
    with pytest.raises(ConflictError) as caught:
        puller.ask()
    assert caught.value.code == ErrorCode.SAZITO_PULL_TOO_SOON and blocked <= caught.value.details["retry_after_seconds"] <= blocked + 1
    _go(puller, blocked - 1)
    assert len(fake.requests) == 1
    puller._clock.now += 1
    puller.ask()
    puller.turn()
    assert len(fake.requests) > 1


def test_a_429_is_obeyed_even_when_the_database_is_busy(puller, fake, monkeypatch):
    monkeypatch.setattr(sazito_pull, "note_read", lambda *a: (_ for _ in ()).throw(RuntimeError()))
    fake.failures = [(429, {"Retry-After": "7200"}, b"")]
    _go(puller, 30)
    assert puller.state()["next_read_in_seconds"] == 7200
    with pytest.raises(ConflictError):
        puller.ask()


def test_a_wrong_key_is_told_and_is_not_no_orders(path, fake, conn, puller):
    puller._client = fake.client("wrong-key-0000")
    fake.orders = [raw_order(1, created=days_ago(1))]
    _go(puller, 30)
    assert get_link(conn)["last_error"] == "KEY_REFUSED" and get_link(conn)["last_read_at"] is None


def test_what_was_read_before_a_failure_is_kept(puller, fake, conn):
    fake.orders = [raw_order(n, created=days_ago(1 + n / 100)) for n in range(1, 61)]
    pages = fake._orders
    fake._orders = lambda path, query, ok: (500, {}) if query["page_number"] == "2" else pages(path, query, ok)
    _go(puller, 30)
    assert len(_ids(conn)) == 50 and get_link(conn)["last_error"] == "HTTP_500"


def test_an_unreadable_order_is_named_until_it_can_be_read(puller, fake, conn):
    fake.orders = [raw_order(1, created=days_ago(1)), raw_order(2, created=days_ago(1)) | {"order_number": None}]
    _go(puller, 30)
    assert _ids(conn) == [1] and puller.state()["unreadable_orders"] == [2] and get_link(conn)["last_error"] is None
    fake.orders[1]["order_number"] = "OR2"
    _go(puller, 600)
    assert _ids(conn) == [1, 2] and puller.state()["unreadable_orders"] == []


def test_a_database_that_cannot_be_written_never_stops_the_thread(puller, fake, monkeypatch, caplog):
    monkeypatch.setattr(sazito_pull, "receive_orders", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Nobody Fictional")))
    fake.orders = [raw_order(1, created=days_ago(1))]
    with caplog.at_level(logging.INFO, "rebel.sazito"):
        _go(puller, 30)
    assert puller.state()["running"] == 0 and puller.state()["next_read_in_seconds"] == 600
    assert "RuntimeError" in caplog.text and "Nobody" not in caplog.text


# ---------------------------------------------------------------- what the server's watcher is told


@pytest.fixture
def told(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNTIME_DIRECTORY", str(tmp_path))
    return lambda: json.loads((tmp_path / "sazito.json").read_text(encoding="utf-8"))


def test_the_watcher_is_told_times_and_codes_only(puller, fake, conn, told, tmp_path):
    fake.orders = [raw_order(1, created=days_ago(1))]
    _go(puller, 30)
    good = told()
    assert set(good) == {"reading_since", "last_read", "error", "webhook_ready", "last_webhook", "unheard"}
    assert abs(good["last_read"] - time.time()) < 5 and abs(good["reading_since"] - time.time()) < 5
    assert (good["error"], good["webhook_ready"], good["last_webhook"], good["unheard"]) == (None, True, None, 0)
    fake.failures = [(401, {}, b"")]
    puller.announce(1)
    _go(puller, 600)
    assert told()["error"] == "KEY_REFUSED" and told()["last_read"] == good["last_read"] and told()["last_webhook"]
    text = (tmp_path / "sazito.json").read_text(encoding="utf-8")
    assert KEY not in text and TOKEN not in text and "127.0.0.1" not in text and not list(tmp_path.glob("*.new"))


def test_before_the_start_moment_the_watcher_hears_that_nothing_is_read(puller, conn, told):
    set_link_settings(conn, import_from=None)
    _go(puller, 30)
    assert told()["reading_since"] is None and told()["last_read"] is None


def test_paid_orders_the_webhook_never_named_are_counted(puller, fake, conn, told):
    puller._alive_since = "2026-01-01 00:00:00"
    unpaid = raw_order(4, created=days_ago(0.1), payment_status="waiting_for_approval")
    fake.orders = [raw_order(n, created=days_ago(0.1)) for n in (1, 2, 3)] + [unpaid]
    _go(puller, 30)
    assert told()["unheard"] == 0  # the webhook still has its half hour
    conn.execute("UPDATE sazito_orders SET received_at = datetime('now', '-31 minutes')")
    conn.commit()
    _go(puller, 600)
    assert told()["unheard"] == 3
    puller.announce(None)  # it speaks again: what it missed before does not count any more
    _go(puller, 1)
    assert told()["unheard"] == 0


def test_after_a_start_only_orders_placed_since_can_be_unheard(puller, fake, conn, told):
    fake.orders = [raw_order(n, created=days_ago(1)) for n in (1, 2, 3)]
    _go(puller, 30)
    conn.execute("UPDATE sazito_orders SET received_at = datetime('now', '-31 minutes')")
    conn.commit()
    _go(puller, 600)
    assert told()["unheard"] == 0


def test_a_folder_that_cannot_be_written_stops_nothing(puller, fake, conn, tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("RUNTIME_DIRECTORY", str(tmp_path / "gone"))
    _go(puller, 30)
    assert get_link(conn)["last_read_at"] and "could not be told" in caplog.text


# ---------------------------------------------------------------- asked for, logged, running


def test_asked_for_it_reads_at_once_and_not_twice(puller, fake):
    _go(puller, 30)
    puller.ask()
    puller.ask()  # a double click: it is already on its way
    assert puller.state()["running"] == 1
    _go(puller, 0)
    count = len(fake.requests)
    with pytest.raises(ConflictError):
        puller.ask()
    puller._clock.now += 30
    puller.ask()
    puller.turn()
    assert len(fake.requests) > count


def test_after_a_failure_a_manager_may_still_ask(puller, fake, conn):
    fake.failures = [(500, {}, b"")]
    _go(puller, 30)
    puller.ask()
    _go(puller, 0)
    assert get_link(conn)["last_error"] is None


def test_the_log_holds_counts_and_nothing_else(puller, fake, conn, caplog):
    fake.orders = [raw_order(1, created=days_ago(1), comment="ring twice")]
    with caplog.at_level(logging.DEBUG, "rebel"):
        _go(puller, 30)
        fake.failures = [(429, {}, b"")]
        _go(puller, 600)
    assert "new=1" in caplog.text and "RATE_LIMITED" in caplog.text
    for secret in (*PRIVATE, KEY, TOKEN, "Nobody", "ring twice", "127.0.0.1", "OR0000000001", "480"):
        assert secret not in caplog.text


def test_the_thread_reads_marks_who_wrote_and_stops(fake, path, conn, monkeypatch):
    monkeypatch.setattr(sazito_pull, "FIRST_SECONDS", 0)
    monkeypatch.setattr(sazito_pull, "GATHER_SECONDS", 0)
    set_link_settings(conn, import_from="2026-01-01")
    fake.orders = [raw_order(1, created=days_ago(1))]
    monkeypatch.setattr(sazito_pull, "read_conf", lambda: fake.conf)
    sazito_pull.start_puller(path)
    try:
        deadline = time.monotonic() + 15
        while get_link(conn)["last_read_at"] is None and time.monotonic() < deadline:
            time.sleep(0.02)
        fake.orders.append(raw_order(2, created=days_ago(20)))
        sazito_pull.announce(2)
        while len(_ids(conn)) < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert _ids(conn) == [1, 2]
    finally:
        thread = sazito_pull._puller
        sazito_pull.stop_puller()
    assert not thread.is_alive() and sazito_pull._puller is None
    assert {r[0] for r in conn.execute("SELECT actor FROM audit_log WHERE entity_type = 'sazito_orders'")} == {"auto:sazito"}


def test_settings_that_cannot_be_used_do_not_stop_the_app(path, tmp_path, monkeypatch, caplog):
    (tmp_path / "sazito.conf").write_text("DOMAIN=shop.example\nAPI_KEY=bad key value\n", encoding="utf-8")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    with caplog.at_level(logging.INFO, "rebel.sazito"):
        sazito_pull.start_puller(path)
    assert sazito_pull._puller is None and "API_KEY" in caplog.text and "bad key" not in caplog.text
    assert sazito_pull.state()["is_set_up"] == 0
