"""server/files/rebel-sazito: what it asks, that nothing is saved before the key was tried, and that no secret is printed. systemd is
played here; the whole way (systemd hands the file to the app) was tried on a real Ubuntu (docs/RUNNING-server.md, section 18)."""

import importlib.util
import os
import stat
import sys
from importlib.machinery import SourceFileLoader
from types import SimpleNamespace

import pytest

from db.connection import PROJECT_ROOT
from tests.fake_sazito import KEY, TOKEN, FakeSazito
from tools.server import sazito_check

OTHER_KEY = "fake-other-key-0000"


@pytest.fixture
def command(tmp_path, monkeypatch):
    path = str(PROJECT_ROOT / "server" / "files" / "rebel-sazito")
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("rebel_sazito", SourceFileLoader("rebel_sazito", path)))
    module.__spec__.loader.exec_module(module)
    module.CONF = tmp_path / "sazito.conf"
    module.typed, module.tried, module.restarts, module.code = [], [], [], "OK"

    def try_out(path):
        module.tried.append(path.read_text(encoding="utf-8"))
        return module.code

    monkeypatch.setattr(module, "try_out", try_out)
    monkeypatch.setattr(module, "restart_app", lambda: module.restarts.append(1) or True)
    monkeypatch.setattr(module.getpass, "getpass", lambda question: module.typed.pop(0))
    monkeypatch.setattr(module, "sys", SimpleNamespace(stdin=SimpleNamespace(isatty=lambda: True)))
    return module


def test_it_asks_for_three_things_tries_the_key_and_saves(command, tmp_path, capsys):
    command.typed = ["https://WWW.Shop.example/fa", f"  {KEY} ", TOKEN]
    assert command.set_up() == 0
    text = f"DOMAIN=shop.example\nAPI_KEY={KEY}\nWEBHOOK_TOKEN={TOKEN}\n"
    assert command.CONF.read_text(encoding="utf-8") == text == command.tried[0] and command.restarts == [1]
    out = capsys.readouterr().out
    assert KEY not in out and TOKEN not in out and "shop.example" not in out
    assert [p.name for p in tmp_path.iterdir()] == ["sazito.conf"]
    if os.name == "posix":
        assert stat.S_IMODE(command.CONF.stat().st_mode) == 0o600


def test_what_was_saved_can_be_read_by_the_app(command, tmp_path, monkeypatch):
    command.typed = ["shop.example", KEY, ""]
    command.set_up()
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    from api.sazito_client import read_conf

    conf = read_conf()
    assert (conf.base, conf.key, conf.webhook_token) == ("https://shop.example", KEY, None)


def test_enter_keeps_what_is_saved(command):
    command.typed = ["shop.example", KEY, ""]
    command.set_up()
    command.typed = ["", "", TOKEN]
    command.set_up()
    command.typed = ["", OTHER_KEY, ""]
    command.set_up()
    assert command.saved() == {"DOMAIN": "shop.example", "API_KEY": OTHER_KEY, "WEBHOOK_TOKEN": TOKEN}


def test_mistakes_are_asked_again(command, capsys):
    command.typed = ["", "no address", "shop.example", "", "two words", "szt_wbh_fake-token-0000", KEY, "short", TOKEN]
    assert command.set_up() == 0 and command.typed == []
    assert "webhook's token, not the API key" in capsys.readouterr().out


def test_a_refused_key_changes_nothing(command, tmp_path):
    command.typed = ["shop.example", KEY, TOKEN]
    command.set_up()
    before = command.CONF.read_text(encoding="utf-8")
    command.code, command.typed = "KEY_REFUSED", ["", OTHER_KEY, ""]
    with pytest.raises(command.Stop, match="does not accept"):
        command.set_up()
    assert command.CONF.read_text(encoding="utf-8") == before and command.restarts == [1]
    assert [p.name for p in tmp_path.iterdir()] == ["sazito.conf"]  # the tried file is gone too


@pytest.mark.parametrize("answer, kept", [("yes", True), ("", False)])
def test_when_sazito_does_not_answer_the_owner_decides(command, monkeypatch, answer, kept):
    command.code, command.typed = "UNREACHABLE", ["shop.example", KEY, ""]
    monkeypatch.setattr("builtins.input", lambda question: answer)
    if kept:
        assert command.set_up() == 0
    else:
        with pytest.raises(command.Stop):
            command.set_up()
    assert command.CONF.exists() is kept


def test_the_key_as_the_token_and_a_pipe_as_a_terminal_are_refused(command):
    command.typed = ["shop.example", KEY, KEY]
    with pytest.raises(command.Stop, match="the same"):
        command.set_up()
    command.sys.stdin.isatty = lambda: False
    with pytest.raises(command.Stop, match="ssh -t"):
        command.set_up()
    assert not command.CONF.exists() and command.tried == []


def test_check_and_remove(command, capsys):
    assert command.check() == 1 and command.remove() == 0 and command.restarts == []
    command.typed = ["shop.example", KEY, TOKEN]
    command.set_up()
    assert command.check() == 0
    command.code = "HTTP_502"
    assert command.check() == 1 and "502" in capsys.readouterr().out
    assert command.remove() == 0 and not command.CONF.exists() and command.restarts == [1, 1]


# ---------------------------------------------------------------- the check, as the app's user


@pytest.mark.parametrize("text, key, word", [
    ("#not-connected", KEY, "NOT_SET_UP"), ("DOMAIN=shop.example\nAPI_KEY=bad key\n", KEY, "BAD_SETTINGS"),
    (None, KEY, "OK"), (None, "fake-wrong-key-0000", "KEY_REFUSED"),
])
def test_the_check_prints_one_word_and_only_reads(tmp_path, monkeypatch, capsys, text, key, word):
    from api.sazito_client import Conf

    fake = FakeSazito()
    try:
        (tmp_path / "sazito.conf").write_text(text or "", encoding="utf-8")
        monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
        if text is None:
            monkeypatch.setattr(sazito_check, "read_conf", lambda: Conf(fake.conf.base, key))
        assert sazito_check.main() == (0 if word == "OK" else 1)
        assert capsys.readouterr().out == word + "\n"
        assert [method for method, _, _ in fake.requests] == (["GET"] if text is None else [])
    finally:
        fake.close()
