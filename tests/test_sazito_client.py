"""api/sazito_client.py: it can only read, the key stays where it belongs, and every way Sazito can fail has a code."""

import ast
import json
import re
import urllib.request
from pathlib import Path

import pytest

from api import sazito_client
from api.sazito_client import Conf, ConfError, SazitoClient, SazitoError, read_conf
from tests.fake_sazito import KEY, TOKEN, FakeSazito, days_ago
from tests.sazito_shop import raw_order

ROOT = Path(__file__).resolve().parent.parent
NETWORK = {"urllib.request", "urllib3", "http.client", "httpx", "requests", "aiohttp", "socket", "ftplib", "smtplib", "websockets"}


@pytest.fixture
def fake():
    server = FakeSazito()
    yield server
    server.close()


def _all(client, filters=None, **more) -> list[dict]:
    return [order for page in client.order_pages(filters or {}, lambda seconds: None, **more) for order in page]


# ---------------------------------------------------------------- only GET


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "get", "TRACE"])
def test_nothing_but_a_get_can_leave_even_if_the_code_asks_for_it(fake, method):
    client = fake.client()
    with pytest.raises(PermissionError):
        client._opener.open(urllib.request.Request(f"{fake.conf.base}/api/v1/orders", method=method), timeout=5)
    assert fake.requests == []


def test_a_get_with_a_body_and_a_plain_url_with_data_are_refused_too(fake):
    client, url = fake.client(), f"{fake.conf.base}/api/v1/orders"
    for request, data in ((urllib.request.Request(url, data=b"{}", method="GET"), None), (url, b"{}"), (url, b"")):
        with pytest.raises(PermissionError):
            client._opener.open(request, data, timeout=5)
    assert fake.requests == []


def test_the_same_guard_stands_in_front_of_https():
    client = SazitoClient(Conf("https://shop.example", KEY))
    before = {type(h).__name__ for h in client._opener.process_request["https"]}
    assert "_OnlyGet" in before and type(client._opener.process_request["https"][0]).__name__ == "_OnlyGet"
    with pytest.raises(PermissionError):
        client._opener.open(urllib.request.Request("https://shop.example/api/v1/products/1", data=b"{}", method="PUT"), timeout=5)


def test_only_the_two_addresses_of_orders_can_be_read(fake):
    for path in ("/api/v1/products", "/api/v1/orders/5", "/api/v1/accounting/bulk", "//elsewhere.example/api/v1/orders"):
        with pytest.raises(PermissionError):
            fake.client()._get(path, {})
    assert fake.requests == [] and sazito_client.PATHS == {"/api/v1/orders", "/api/v1/orders/list"}


def test_every_request_of_every_kind_of_read_is_a_get(fake):
    fake.orders = [raw_order(n, created=days_ago(1)) for n in range(1, 121)]
    client = fake.client()
    _all(client), _all(client, {"ids": "3,4"}), _all(client, {"ids": "999"}), client.check_key()
    assert len(fake.requests) >= 6 and {method for method, _, _ in fake.requests} == {"GET"}
    assert set(fake.keys) == {KEY}


def _imports(tree) -> set[str]:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names |= {node.module} | {f"{node.module}.{alias.name}" for alias in node.names}
    return names


def test_no_other_code_of_the_app_can_reach_the_network():
    """The app is api/, db/, pdf/ and config/ (tools/ are run by hand or by the server). A second client would go around the guard."""
    found = {
        path.relative_to(ROOT).as_posix()
        for folder in ("api", "db", "pdf", "config") for path in (ROOT / folder).rglob("*.py")
        if _imports(ast.parse(path.read_text(encoding="utf-8"))) & NETWORK
    }
    assert found == {"api/sazito_client.py"}


def test_the_client_builds_one_request_and_it_is_a_get():
    tree = ast.parse((ROOT / "api" / "sazito_client.py").read_text(encoding="utf-8"))
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    requests = [c for c in calls if ast.unparse(c.func).endswith(".Request")]
    assert len(requests) == 1 and {k.arg: ast.unparse(k.value) for k in requests[0].keywords if k.arg != "headers"} == {"method": "'GET'"}
    assert len([c for c in calls if ast.unparse(c.func).endswith(".open")]) == 1
    assert not [c for c in calls if ast.unparse(c.func).endswith(("urlopen", "HTTPConnection", "HTTPSConnection"))]


def test_the_key_header_is_sent_from_two_places_only():
    """The app's client, and the hand-run tool that read the samples (tests/test_sazito_samples.py: only GET as well)."""
    found = {path.relative_to(ROOT).as_posix() for folder in ("api", "db", "pdf", "config", "tools", "server")
             for path in (ROOT / folder).rglob("*") if path.is_file() and b"X-API-Key" in path.read_bytes() and path.suffix != ".pyc"}
    assert found == {"api/sazito_client.py", "tools/sazito_samples/__main__.py"}


# ---------------------------------------------------------------- pages


def test_the_pages_are_small_and_every_order_comes_once(fake):
    fake.orders = [raw_order(n, created=days_ago(n / 100)) for n in range(1, 106)]
    pauses = []
    pages = list(fake.client().order_pages({"start_date": "2026-01-01T00:00:00Z"}, lambda s: pauses.append(s)))
    assert [len(p) for p in pages] == [50, 50, 5] and [o["id"] for p in pages for o in p] == list(range(1, 106))
    assert pauses == [1.0, 1.0] and [q["page_size"] for _, _, q in fake.requests] == ["50"] * 3


def test_a_full_last_page_asks_for_nothing_more(fake):
    fake.orders = [raw_order(n, created=days_ago(1)) for n in range(1, 51)]
    assert len(_all(fake.client())) == 50 and len(fake.requests) == 1


def test_it_stops_when_the_app_stops(fake):
    fake.orders = [raw_order(n, created=days_ago(1)) for n in range(1, 106)]
    assert [len(p) for p in fake.client().order_pages({}, lambda s: True)] == [50]


# ---------------------------------------------------------------- how many a minute


def test_never_more_than_its_share_in_any_minute(fake):
    """Sazito allows 60; the app keeps to a third, so that even two restarts within a minute stay below."""
    now, sent, waited = [1000.0], [], []

    def wait(seconds):
        waited.append(seconds)
        now[0] += seconds

    client = SazitoClient(fake.conf, wait=wait, clock=lambda: now[0])
    for number in range(90):
        client.check_key()
        sent.append(now[0])
        now[0] += (0, 0.3, 7)[number % 3]
    assert len(fake.requests) == 90 and waited
    assert max(sum(1 for t in sent if start <= t < start + 60) for start in sent) == sazito_client.MOST_REQUESTS == 20
    assert sazito_client.MOST_REQUESTS * 3 <= 60 and sazito_client.PAGE_SIZE <= 100


def test_a_request_that_waits_is_not_sent_when_the_app_stops(fake):
    client = SazitoClient(fake.conf, wait=lambda s: True, clock=lambda: 0.0)
    for _ in range(20):
        client.check_key()
    with pytest.raises(sazito_client.Stopped):
        client.check_key()
    assert len(fake.requests) == 20


def test_a_date_filter_that_is_ignored_does_not_read_the_whole_shop(fake):
    fake.orders, fake.ignores_dates = [raw_order(n, created=days_ago(n)) for n in range(1, 101)], True
    assert len(_all(fake.client(), {"start_date": days_ago(3)}, oldest=days_ago(3))) == 50 and len(fake.requests) == 1


def test_a_list_that_never_ends_is_an_error(fake, monkeypatch):
    monkeypatch.setattr(sazito_client, "MAX_PAGES", 3)
    fake.orders = [raw_order(n, created=days_ago(1)) for n in range(1, 202)]
    with pytest.raises(SazitoError, match="BAD_ANSWER"):
        _all(fake.client())


# ---------------------------------------------------------------- failures


def test_an_empty_answer_is_believed_only_with_a_good_key(fake):
    assert _all(fake.client()) == []
    assert fake.paths() == ["/api/v1/orders", "/api/v1/orders/list"]
    fake.orders = [raw_order()]
    with pytest.raises(SazitoError, match="KEY_REFUSED"):
        _all(fake.client("wrong-key-0000"))


@pytest.mark.parametrize("status, headers, body, code, wait", [
    (401, {}, b"", "KEY_REFUSED", None), (403, {}, b"", "KEY_REFUSED", None), (429, {}, b"", "RATE_LIMITED", None),
    (429, {"Retry-After": "120"}, b"", "RATE_LIMITED", 120), (429, {"Retry-After": "Wed, 30 Dec 2026 10:00:00 GMT"}, b"", "RATE_LIMITED", None),
    (429, {"Retry-After": "-5"}, b"", "RATE_LIMITED", None), (500, {}, b"x", "HTTP_500", None), (503, {"Retry-After": "7"}, b"", "HTTP_503", 7),
    (404, {}, b"", "HTTP_404", None), (200, {}, b"<html>blocked</html>", "BAD_ANSWER", None), (200, {}, b"[]", "BAD_ANSWER", None),
    (200, {}, b'{"result": null}', "BAD_ANSWER", None), (200, {}, b'{"result": {"orders": 5}}', "BAD_ANSWER", None),
    (200, {}, b'{"result": {"orders": []}, "error": "no"}', "BAD_ANSWER", None), (200, {}, b"[" * 5000, "BAD_ANSWER", None),
    (200, {"Content-Length": "500"}, b"cut", "BAD_ANSWER", None),
], ids=lambda value: str(value)[:20])
def test_each_failure_has_its_code_and_is_tried_once(fake, status, headers, body, code, wait):
    fake.failures = [(status, headers, body)]
    with pytest.raises(SazitoError) as caught:
        _all(fake.client())
    assert (caught.value.code, caught.value.retry_after) == (code, wait) and len(fake.requests) == 1


def test_a_redirect_is_not_followed_with_the_key(fake):
    other = FakeSazito()
    try:
        fake.failures = [(302, {"Location": f"{other.conf.base}/api/v1/orders"}, b"")]
        with pytest.raises(SazitoError, match="HTTP_302"):
            _all(fake.client())
        assert other.requests == []
    finally:
        other.close()


def test_a_slow_or_absent_sazito_is_unreachable(monkeypatch):
    fake = FakeSazito()
    fake.close()
    with pytest.raises(SazitoError, match="UNREACHABLE") as caught:
        _all(fake.client())
    assert "127.0.0.1" not in str(caught.value) and caught.value.__cause__ is None and caught.value.__suppress_context__


def test_an_answer_that_is_too_large_is_dropped(fake, monkeypatch):
    monkeypatch.setattr(sazito_client, "MAX_BYTES", 100)
    fake.orders = [raw_order()]
    with pytest.raises(SazitoError, match="BAD_ANSWER"):
        _all(fake.client())


# ---------------------------------------------------------------- the settings


def _conf_file(tmp_path, monkeypatch, text: str) -> None:
    (tmp_path / "sazito.conf").write_text(text, encoding="utf-8")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))


def test_the_settings_come_from_what_systemd_hands_over_and_nowhere_else(tmp_path, monkeypatch):
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    monkeypatch.chdir(tmp_path)
    for name in ("SAZITO_API_KEY", "API_KEY", "SAZITO_KEY"):
        monkeypatch.setenv(name, KEY)
    (tmp_path / "sazito.conf").write_text(f"DOMAIN=shop.example\nAPI_KEY={KEY}\n", encoding="utf-8")
    assert read_conf() is None  # a file that merely lies there is not read
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path / "other"))
    assert read_conf() is None
    source = (ROOT / "api" / "sazito_client.py").read_text(encoding="utf-8")
    assert re.findall(r"environ\S*", source) == ['environ.get("CREDENTIALS_DIRECTORY")'] and "home()" not in source


def test_a_good_file_is_https_and_its_secrets_are_not_printed(tmp_path, monkeypatch):
    _conf_file(tmp_path, monkeypatch, f"# comment\nDOMAIN = shop.example\nAPI_KEY={KEY}==\nWEBHOOK_TOKEN={TOKEN}\n")
    conf = read_conf()
    assert (conf.base, conf.key, conf.webhook_token) == ("https://shop.example", KEY + "==", TOKEN)
    assert KEY not in repr(conf) and TOKEN not in repr(conf) and "shop" not in repr(conf)
    _conf_file(tmp_path, monkeypatch, f"DOMAIN=shop.example\nAPI_KEY={KEY}\nWEBHOOK_TOKEN=\n")
    assert read_conf().webhook_token is None


def test_a_server_that_is_not_connected_hands_over_a_file_of_a_comment(tmp_path, monkeypatch):
    unit = (ROOT / "server" / "files" / "rebel.service").read_text(encoding="utf-8")
    _conf_file(tmp_path, monkeypatch, re.search(r"^SetCredential=sazito\.conf:(.*)$", unit, re.M).group(1))
    assert read_conf() is None
    _conf_file(tmp_path, monkeypatch, "")
    assert read_conf() is None


@pytest.mark.parametrize("text, named", [
    ("DOMAIN=", "DOMAIN"), (f"DOMAIN=http://shop.example\nAPI_KEY={KEY}", "DOMAIN"), ("DOMAIN=shop.example", "API_KEY"),
    ("DOMAIN=shop.example\nAPI_KEY=has space inside", "API_KEY"), (f"DOMAIN=shop.example\nAPI_KEY={KEY}\nWEBHOOK_TOKEN=short", "WEBHOOK_TOKEN"),
])
def test_a_bad_file_is_told_by_the_name_of_the_line(tmp_path, monkeypatch, text, named):
    _conf_file(tmp_path, monkeypatch, text)
    with pytest.raises(ConfError) as caught:
        read_conf()
    assert str(caught.value) == named
