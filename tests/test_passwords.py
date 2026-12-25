"""db/passwords.py: the hash, its parameters, the digits of a Persian keyboard, and the rules for a new password."""

import pytest

from db import passwords
from db.errors import ErrorCode, ValidationError

PASSWORD = "copper-lamp-47"
REAL_COST = (2**16, 8, 2)


def test_the_real_cost_is_the_strong_one(monkeypatch):
    source = open(passwords.__file__, encoding="utf-8").read()
    assert "COST = (2**16, 8, 2)" in source  # conftest lowers it for the other tests
    monkeypatch.setattr(passwords, "COST", REAL_COST)
    stored = passwords.hash_password(PASSWORD)
    assert stored.startswith("scrypt$65536$8$2$")
    assert passwords.verify_password(PASSWORD, stored)


def test_a_hash_is_salted_and_never_holds_the_password():
    first, second = passwords.hash_password(PASSWORD), passwords.hash_password(PASSWORD)
    assert first != second and PASSWORD not in first
    assert passwords.verify_password(PASSWORD, first) and passwords.verify_password(PASSWORD, second)
    assert not passwords.verify_password(PASSWORD + "x", first)


def test_persian_and_arabic_digits_are_the_same_password():
    stored = passwords.hash_password("lamp-1405-copper")
    assert passwords.verify_password("lamp-۱۴۰۵-copper", stored)
    assert passwords.verify_password("lamp-١٤٠٥-copper", stored)


@pytest.mark.parametrize("stored", ["", "plain", "scrypt$x$8$1$aa$bb", "md5$16$8$1$aa$bb", "scrypt$16$8$1$###$bb"])
def test_a_damaged_hash_opens_nothing(stored):
    assert not passwords.verify_password(PASSWORD, stored)


def test_a_hash_with_an_older_cost_is_renewed():
    stored = passwords.hash_password(PASSWORD)
    assert not passwords.needs_rehash(stored)
    assert passwords.needs_rehash(stored.replace("$16$", "$8$", 1))


@pytest.mark.parametrize("password, reason", [
    ("short-one", "short"),
    ("x" * 129, "long"),
    ("aaaaaaaaaaaa", "common"),
    ("121212121212", "common"),
    ("1234567890", "common"),
    ("۱۲۳۴۵۶۷۸۹۰", "common"),
    ("Password123!", "common"),
    ("mina.karimi1405", "common"),
])
def test_a_weak_password_is_refused_with_the_reason(password, reason):
    with pytest.raises(ValidationError) as caught:
        passwords.check_new_password(password, "Mina.Karimi")
    assert caught.value.code == ErrorCode.PASSWORD_WEAK
    assert caught.value.details == {"min_length": 10, "reason": reason}
    assert password not in str(caught.value)


def test_a_good_password_and_a_one_time_one_pass():
    passwords.check_new_password(PASSWORD, "mina")
    passwords.check_new_password("چراغ مسی روی میز", "mina")
    made = {passwords.one_time_password() for _ in range(50)}
    assert len(made) == 50
    for password in made:
        assert len(password) == 14 and not set(password) & set("0O1lI")
        passwords.check_new_password(password, "mina")
