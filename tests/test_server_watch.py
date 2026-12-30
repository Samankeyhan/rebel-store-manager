"""server/files/rebel-watch: what it says, when, and that nothing is lost when the chat cannot be reached. The looks at a real nginx, sshd and
systemd were tried on a real Ubuntu (docs/RUNNING-server.md); here the clock, the disk and the channel are played."""

import importlib.util
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.machinery import SourceFileLoader
from types import SimpleNamespace

import pytest

from db.connection import PROJECT_ROOT


@pytest.fixture
def watch(tmp_path, monkeypatch):
    path = str(PROJECT_ROOT / "server" / "files" / "rebel-watch")
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("rebel_watch", SourceFileLoader("rebel_watch", path)))
    module.__spec__.loader.exec_module(module)
    module.HOME, module.BACKUPS = tmp_path / "state", tmp_path / "backups"
    module.CONF, module.SETUP, module.PULL_KEYS = tmp_path / "alerts.conf", tmp_path / "setup.conf", tmp_path / "pull_keys"
    module.TLS, module.TRUST = tmp_path / "tls", tmp_path / "emergency.crt"  # never those of the computer the tests run on
    module.SAZITO_CONF, module.SAZITO = tmp_path / "sazito.conf", tmp_path / "sazito.json"
    module.SETUP.write_text("DOMAIN=panel.example.test\n")
    module.BACKUPS.mkdir()
    module.clock = [1_800_000_000.0]
    monkeypatch.setattr(module, "run", lambda *args: module.failed if "is-failed" in args else "")  # no systemd here
    module.failed = "inactive"
    monkeypatch.setattr(module, "time", SimpleNamespace(**{**vars(time), "time": lambda: module.clock[0], "sleep": lambda s: None}))
    return module


@pytest.fixture
def chat(watch):
    """tell() against a list; `chat.off` plays a chat that cannot be reached."""
    said, state = [], {}

    def say(text):
        if box.off:
            raise watch.Failed("Bale does not answer")
        said.append(text)

    def look(minutes=5, **found):
        watch.clock[0] += minutes * 60
        said.clear()
        watch.tell(state, found, say)
        return list(said)

    box = SimpleNamespace(look=look, state=state, off=False)
    return box


DOWN = ("پنل جواب نمی‌دهد.", 6 * 3600)


def test_one_message_when_it_breaks_and_one_when_it_is_over(chat):
    assert chat.look(app=None) == []
    first = chat.look(app=DOWN)
    assert len(first) == 1 and "پنل جواب نمی‌دهد" in first[0]
    assert chat.look(app=DOWN) == [] and chat.look(app=DOWN) == []
    over = chat.look(app=None)
    assert len(over) == 1 and "دوباره جواب می‌دهد" in over[0] and "15 دقیقه" in over[0]
    assert chat.look(app=None) == []


def test_what_goes_on_is_said_again_but_seldom(chat):
    chat.look(app=DOWN)
    assert sum(len(chat.look(app=DOWN)) for _ in range(12 * 24)) == 4  # one day, every 6 hours


def test_nothing_is_lost_when_the_chat_cannot_be_reached(chat):
    chat.off = True
    assert chat.look(app=DOWN) == [] and chat.state["failed"]
    chat.off = False
    assert "پنل جواب نمی‌دهد" in chat.look(app=DOWN)[0] and chat.state["failed"] is None


def test_an_outage_that_nobody_heard_of_is_told_afterwards(chat):
    chat.off = True
    chat.look(app=DOWN)
    chat.look(minutes=40, app=None)
    chat.off = False
    late = chat.look(minutes=60, app=None)
    assert len(late) == 1 and "40 دقیقه" in late[0]


def test_other_problems_that_came_and_went_unheard_are_dropped(chat):
    chat.off = True
    chat.look(disk=("پر", 86400))
    chat.look(disk=None)
    chat.off = False
    assert chat.look(disk=None) == [] and chat.state["problems"] == {}


def test_a_look_that_was_skipped_changes_nothing(chat):
    chat.look(app=DOWN)
    assert chat.look() == []  # during an update the app is not looked at
    assert "app" in chat.state["problems"]


def test_it_breaks_again_before_the_end_was_told(chat):
    chat.look(app=DOWN)
    chat.off = True
    chat.look(app=None)
    chat.off = False
    assert chat.look(app=DOWN) == [] and "over" not in chat.state["problems"]["app"]


def put_backup(watch, hours: float, **status):
    path = watch.BACKUPS / "daily-2026-12-27-061900.db"
    path.write_bytes(b"x")
    path.with_name(path.name + ".sha256").write_text("x")
    os.utime(path, (watch.clock[0] - hours * 3600,) * 2)
    (watch.BACKUPS / "status.json").write_text(json.dumps({"ok": True, "check": 0, **status}))


def test_the_backups_are_judged_by_age_and_result(watch):
    assert "هیچ پشتیبانی" in watch.look_at_backup()[0]
    put_backup(watch, 6)
    assert watch.look_at_backup() is None
    put_backup(watch, 14)
    assert "14 ساعت پیش" in watch.look_at_backup()[0]
    put_backup(watch, 1, ok=False, reason="disk_full")
    assert "دیسک پر است" in watch.look_at_backup()[0]
    put_backup(watch, 1, check=1)
    assert "بررسی داده‌ها" in watch.look_at_backup()[0]


def test_a_backup_that_could_not_even_write_its_status(watch):
    put_backup(watch, 1)
    watch.failed = "failed\n"
    assert "ناموفق" in watch.look_at_backup()[0]


def test_a_backup_without_its_checksum_does_not_count(watch):
    put_backup(watch, 1)
    (watch.BACKUPS / "daily-2026-12-27-061900.db.sha256").unlink()
    assert watch.look_at_backup() is not None


def test_the_disk_does_not_flutter_at_the_border(watch, monkeypatch):
    def disk(free, total=40e9):
        monkeypatch.setattr(watch.shutil, "disk_usage", lambda path: SimpleNamespace(free=free, total=total))

    disk(5e9)
    assert watch.look_at_disk(False) is None
    disk(3.9e9)
    assert "10٪" in watch.look_at_disk(False)[0]
    disk(4.2e9)
    assert watch.look_at_disk(False) is None and watch.look_at_disk(True) is not None
    disk(2.9e9, 20e9)
    assert watch.look_at_disk(False) is not None


def test_a_certificate_is_told_weekly_and_then_daily(watch, monkeypatch):
    for days, expected in ((75, None), (29, 7 * 86400), (9, 86400), (None, 86400)):
        monkeypatch.setattr(watch, "certificate", lambda domain, days=days: (days, ""))
        found = watch.look_at_certificate("x")
        assert (found and found[1]) == expected


def test_the_certificate_for_emergencies_is_no_alarm_until_it_is_not_needed_any_more(watch, monkeypatch):
    left = {"used": 300, "lets_encrypt": -5}
    monkeypatch.setattr(watch, "certificate", lambda domain: (left["used"], ""))
    monkeypatch.setattr(watch, "lets_encrypt_days", lambda domain: left["lets_encrypt"])
    monkeypatch.setattr(watch, "emergency", lambda: True)
    assert watch.look_at_certificate("x") is None  # the cut goes on, and everybody can work
    left["lets_encrypt"] = 89
    text, again = watch.look_at_certificate("x")
    assert "rebel-certificate --normal" in text and again == 7 * 86400
    left.update(used=20, lets_encrypt=None)
    assert "--emergency" in watch.look_at_certificate("x")[0]


def test_the_certificate_is_looked_at_under_both_names(watch, monkeypatch):
    asked, good_for = [], ["panel.example.test", "www.panel.example.test"]

    class Tls:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def getpeercert(self):
            return {"notAfter": time.strftime("%b %d %H:%M:%S %Y GMT", time.gmtime(watch.clock[0] + 50.5 * 86400))}

    def wrap(raw, server_hostname):
        asked.append(server_hostname)
        if server_hostname not in good_for:
            error = watch.ssl.SSLCertVerificationError()
            error.verify_message = "Hostname mismatch"
            raise error
        return Tls()

    monkeypatch.setattr(watch.ssl, "create_default_context", lambda: SimpleNamespace(wrap_socket=wrap))
    monkeypatch.setattr(watch.socket, "create_connection", lambda *args, **kwargs: Tls())
    assert watch.certificate("panel.example.test") == (50, "") and asked == good_for
    good_for.pop()
    assert watch.certificate("panel.example.test") == (None, "www.panel.example.test: Hostname mismatch")


def test_no_answer_says_nothing_about_the_certificate(watch, monkeypatch):
    """nginx is down: that is the alert of the app, and the certificate is neither good nor bad again."""
    def refused(domain):
        raise ConnectionRefusedError

    monkeypatch.setattr(watch, "busy", lambda: False)
    monkeypatch.setattr(watch, "app_answers", lambda domain: False)
    monkeypatch.setattr(watch, "certificate", refused)
    watch.save({"problems": {"certificate": {"since": 1, "told": watch.clock[0], "text": "x", "again": 86400}}})
    watch.watch()
    problems = watch.load()["problems"]
    assert "over" not in problems["certificate"] and "app" in problems


KEYS = "256 SHA256:aaa owner laptop (ED25519)\n256 SHA256:bbb shop staff laptop (ED25519)\n"


def play_logins(watch, monkeypatch, *logins, user="rebel-pulled"):
    log = "".join(f"{when:.6f} host sshd[1]: Accepted publickey for {user} from 203.0.113.9 port 5 ssh2: ED25519 {key}\n" for when, key in logins)

    def run(*args):
        if args[0] == "ssh-keygen":
            return KEYS
        pattern = args[-1].removeprefix("--grep=^")
        return "".join(line + "\n" for line in log.splitlines() if pattern in line)

    monkeypatch.setattr(watch, "run", run)


def test_the_pcs_that_fetch_the_backups(watch, monkeypatch):
    state, now = {}, watch.clock[0]
    play_logins(watch, monkeypatch)
    assert watch.look_at_pulls(state) is None  # no PC was set up
    watch.PULL_KEYS.write_text("x")
    play_logins(watch, monkeypatch, (now - 3600, "SHA256:aaa"))
    assert watch.look_at_pulls(state) is None
    assert watch.pull_names() == {"SHA256:aaa": "owner laptop", "SHA256:bbb": "shop staff laptop"}
    play_logins(watch, monkeypatch)
    watch.clock[0] += 23 * 3600
    assert watch.look_at_pulls(state) is None
    watch.clock[0] += 3600
    # a PC that logged in but did not get everything has no copy; only the receipt counts
    play_logins(watch, monkeypatch, (watch.clock[0] - 60, "SHA256:aaa"), user="rebel-pull")
    text, again = watch.look_at_pulls(state)
    assert "24 ساعت" in text and again == 86400
    play_logins(watch, monkeypatch, (watch.clock[0] - 60, "SHA256:removed"))
    assert watch.look_at_pulls(state)  # a key that was taken away counts for nothing
    play_logins(watch, monkeypatch, (watch.clock[0] - 60, "SHA256:bbb"))
    assert watch.look_at_pulls(state) is None  # one of the two is enough


@pytest.fixture
def shop(watch):
    """The connected web shop: shop(...) writes what the app says and returns what the watcher makes of it."""
    watch.SAZITO_CONF.write_text("")
    state = {}

    def look(**facts):
        now = watch.clock[0]
        told = {"reading_since": now - DAY, "last_read": now - 60, "error": None, "webhook_ready": True, "last_webhook": None, "unheard": 0}
        watch.SAZITO.write_text(json.dumps(told | facts))
        return watch.look_at_sazito(state)

    look.state = state
    return look


DAY = 86400


def test_a_refused_key_is_told_at_once_and_is_over_after_a_good_read(watch, shop):
    now = watch.clock[0]
    assert shop() == {"sazito-key": None, "sazito-read": None, "sazito-webhook": None}
    text, again = shop(error="KEY_REFUSED")["sazito-key"]
    assert "کلید" in text and "rebel-sazito --setup" in text and again == DAY
    assert "sazito-read" not in shop(error="KEY_REFUSED", last_read=now - 5 * 3600)  # one problem, one message
    assert "sazito-key" not in shop(error="UNREACHABLE")  # nobody knows whether the key is good now
    assert shop(error="BAD_SETTINGS")["sazito-key"]


def test_two_hours_without_a_good_read(watch, shop):
    now = watch.clock[0]
    assert shop(error="UNREACHABLE", last_read=now - 7100)["sazito-read"] is None
    text, _ = shop(error="UNREACHABLE", last_read=now - 7300)["sazito-read"]
    assert "2 ساعت" in text and "جواب نمی‌دهد" in text
    assert "خطای 502" in shop(error="HTTP_502", last_read=now - 7300)["sazito-read"][0]
    assert shop(last_read=now - 7300)["sazito-read"]  # it died without a word
    assert shop(error="UNREACHABLE", last_read=None, reading_since=now - 7300)["sazito-read"]  # never once
    assert "sazito-read" not in shop(error="UNREACHABLE", last_read=now - 9 * DAY, reading_since=now - 60)  # just started
    assert "sazito-read" not in shop(last_read=None, reading_since=None)  # no start moment yet


def test_a_silent_webhook_is_over_only_when_it_is_heard(watch, shop):
    now = watch.clock[0]
    assert shop(unheard=1)["sazito-webhook"] is None  # one call can get lost
    text, _ = shop(unheard=2)["sazito-webhook"]
    assert "ساکت" in text
    shop.state["problems"]["sazito-webhook"] = {"since": now, "told": now}
    assert "sazito-webhook" not in shop(unheard=0)  # the app started anew: that proves nothing
    assert shop(unheard=0, last_webhook=now + 5)["sazito-webhook"] is None
    assert shop(webhook_ready=False) .get("sazito-webhook", "left out") == "left out" and "sazito-webhook" not in shop.state["problems"]


def test_nothing_is_said_about_a_shop_that_is_not_connected_or_an_app_that_is_down(watch, shop):
    shop()
    shop.state["problems"]["sazito-key"] = {"since": 1, "told": 1}
    watch.SAZITO.unlink()
    assert watch.look_at_sazito(shop.state) == {} and "sazito-key" in shop.state["problems"]
    for junk in ("", "[]", "no json"):
        watch.SAZITO.write_text(junk)
        assert watch.look_at_sazito(shop.state) == {}
    watch.SAZITO_CONF.unlink()
    assert watch.look_at_sazito(shop.state) == {} and shop.state["problems"] == {}


def test_the_status_line_of_the_web_shop(watch, shop):
    def line(**facts):
        shop(**facts)
        return watch.sazito_line(shop.state, lambda moment: "NOW" if moment else "never")

    assert line() == (True, "orders last read NOW, webhook last heard never")
    good, text = line(error="KEY_REFUSED", webhook_ready=False)
    assert not good and "webhook not set up" in text and "KEY_REFUSED" in text
    good, text = line(unheard=3)
    assert not good and "WEBHOOK SILENT" in text
    assert "before the start moment" in line(last_read=None, reading_since=None)[1]
    assert "\x1b" not in line(error="\x1b[31mBAD")[1]  # the app's file is not trusted by root's terminal
    watch.SAZITO_CONF.unlink()
    assert "not connected" in watch.sazito_line({}, str)[1]


def test_every_problem_has_a_word_for_its_end(watch):
    source = (PROJECT_ROOT / "server" / "files" / "rebel-watch").read_text(encoding="utf-8")
    assert {"sazito-key", "sazito-read", "sazito-webhook"} <= set(watch.GOOD_AGAIN) and source.count("def look_at_sazito") == 1


def test_the_result_of_an_update_is_told_once_and_survives_an_outage(watch, monkeypatch):
    monkeypatch.setattr(watch.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(watch, "busy", lambda: True)
    for look in ("look_at_backup", "look_at_pulls", "look_at_disk", "look_at_certificate"):
        monkeypatch.setattr(watch, look, lambda *args: None)
    said = []

    def channel(conf, text):
        if not channel.on:
            raise watch.Failed("no")
        said.append(text)

    channel.on = False
    watch.event("recovered")
    watch.watch()  # no channel was set up: this one is dropped, not kept for later
    monkeypatch.setitem(watch.CHANNELS, "bale", channel)
    watch.CONF.write_text("CHANNEL=bale\n")
    watch.event("rolled-back")
    watch.watch()
    channel.on = True
    watch.watch()
    watch.watch()
    assert len(said) == 1 and "نسخهٔ قبلی" in said[0] and said[0].endswith("panel.example.test")


def test_one_broken_look_does_not_silence_the_others(watch, monkeypatch, capsys):
    def broken(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(watch, "busy", lambda: False)
    monkeypatch.setattr(watch, "look_at_disk", broken)
    monkeypatch.setattr(watch, "app_answers", lambda domain: False)
    monkeypatch.setattr(watch, "look_at_certificate", lambda domain: None)
    assert watch.watch() == 0
    assert set(json.loads((watch.HOME / "state.json").read_text(encoding="utf-8"))["problems"]) == {"app", "backup"}
    assert "disk: could not look" in capsys.readouterr().out


class Bale(BaseHTTPRequestHandler):
    """The parts of https://docs.bale.ai/ that are used."""

    asked: list = []
    updates: list = []

    def do_POST(self):
        _, bot, method = self.path.split("/")
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.asked.append((method, body))
        if bot != "bot123:good":
            return self.answer(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
        result = {"getMe": {"username": "panel_bot"}, "getUpdates": self.updates}.get(method, {"message_id": 1})
        self.answer(200, {"ok": True, "result": result})

    def answer(self, code, body):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def bale():
    Bale.asked, Bale.updates = [], []
    server = HTTPServer(("127.0.0.1", 0), Bale)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_bale_gets_the_message_and_a_wrong_token_is_explained_without_showing_it(watch, bale):
    conf = {"CHANNEL": "bale", "BALE_API": bale, "BALE_TOKEN": "123:good", "BALE_CHAT": "-55"}
    watch.send("سلام", conf)
    assert Bale.asked == [("sendMessage", {"chat_id": -55, "text": "سلام\npanel.example.test"})]
    with pytest.raises(watch.Failed) as wrong:
        watch.send("سلام", {**conf, "BALE_TOKEN": "123:secret"})
    assert "Unauthorized" in str(wrong.value) and "secret" not in str(wrong.value)
    with pytest.raises(watch.Failed) as gone:
        watch.send("سلام", {**conf, "BALE_API": "http://127.0.0.1:9", "BALE_TOKEN": "123:secret"})
    assert "does not answer" in str(gone.value) and "secret" not in str(gone.value)


def test_the_setup_finds_the_group_and_saves_only_after_the_test_message_arrived(watch, bale, monkeypatch):
    watch.CONF.write_text(f"BALE_API={bale}\n")
    Bale.updates = [{"message": {"chat": {"id": 7, "type": "private"}}}, {"message": {"chat": {"id": -55, "type": "group", "title": "هشدارها"}}}]
    tokens, answers = iter(["nonsense", "123:bad", "123:good"] * 2), iter(["", "no", "", "yes"])
    monkeypatch.setattr(watch.getpass, "getpass", lambda prompt: next(tokens))
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert watch.set_up() == 1 and "123:good" not in watch.CONF.read_text()
    assert watch.set_up() == 0
    assert watch.settings(watch.CONF) == {"BALE_API": bale, "CHANNEL": "bale", "BALE_TOKEN": "123:good", "BALE_CHAT": "-55"}


def test_without_a_channel_it_says_how(watch):
    with pytest.raises(watch.Failed, match="--setup"):
        watch.send("x", {})


def test_no_text_holds_markdown_or_data(watch):
    texts = [*watch.EVENTS.values(), *watch.GOOD_AGAIN.values(), *watch.REASONS.values()]
    assert not [text for text in texts if set(text) & set("*_[]`")]
