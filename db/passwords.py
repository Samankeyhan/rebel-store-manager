"""Password hashing (scrypt, from Python's own library) and the rules for a new password. Pure functions, no database.
A stored hash carries its own parameters (`scrypt$N$r$p$salt$hash`), so raising COST later keeps the old ones working;
`needs_rehash` says when a login should store a new one.
A password is compared after `_normalize`: Unicode NFKC and ASCII digits, so «۱۲۳» and "123" are the same password whatever
keyboard typed it. At most HASHES_AT_ONCE run together: each takes 64 MB, and a flood of logins must not fill the memory."""

import base64
import hashlib
import hmac
import secrets
import threading
import unicodedata

from db.errors import ErrorCode, ValidationError

COST = (2**16, 8, 2)  # N, r, p: 64 MB and about half a second (one of OWASP's equivalent settings)
MIN_LENGTH = 10
MAX_LENGTH = 128
MIN_DIFFERENT = 5  # different characters: refuses "aaaaaaaaaa" and "1212121212"
HASHES_AT_ONCE = 2

_SCHEME = "scrypt"
_MAX_MEMORY = 256 * 1024 * 1024
_slots = threading.BoundedSemaphore(HASHES_AT_ONCE)
_TO_ASCII_DIGITS = {0x660 + i: 0x30 + i for i in range(10)} | {0x6F0 + i: 0x30 + i for i in range(10)}

# The start of these makes a password guessable even at full length. Compared without case.
_COMMON = (
    "1234567890", "0123456789", "0987654321", "9876543210", "qwertyuiop", "asdfghjkl", "1q2w3e4r5t", "1qaz2wsx3e",
    "password12", "password123", "passw0rd", "iloveyou", "administrator", "admin12345", "welcome123", "letmein123",
    "abcdefghij", "abcd123456", "abc1234567", "q1w2e3r4t5", "zaq12wsx", "11223344", "123123123", "changeme",
)
# No 0/O, 1/l/I: a one-time password is read from a screen or a paper.
_ONE_TIME_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def _normalize(password: str) -> bytes:
    return unicodedata.normalize("NFKC", password).translate(_TO_ASCII_DIGITS).encode("utf-8")


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    with _slots:
        return hashlib.scrypt(_normalize(password), salt=salt, n=n, r=r, p=p, maxmem=_MAX_MEMORY, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = COST
    encoded = [base64.b64encode(part).decode("ascii") for part in (salt, _derive(password, salt, n, r, p))]
    return "$".join([_SCHEME, str(n), str(r), str(p), *encoded])


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, expected = stored.split("$")
        if scheme != _SCHEME:
            return False
        return hmac.compare_digest(
            _derive(password, base64.b64decode(salt), int(n), int(r), int(p)), base64.b64decode(expected)
        )
    except ValueError:  # a damaged hash opens nothing
        return False


def needs_rehash(stored: str) -> bool:
    return stored.split("$")[1:4] != [str(part) for part in COST]


def check_new_password(password: str, username: str = "", field: str = "new_password") -> None:
    """Raise PASSWORD_WEAK unless the password is long enough and not an obvious one."""
    text = _normalize(password).decode("utf-8")

    def refuse(reason: str) -> None:
        raise ValidationError(
            f"The password is too weak ({reason}); at least {MIN_LENGTH} characters, not a common one", field=field,
            code=ErrorCode.PASSWORD_WEAK, details={"min_length": MIN_LENGTH, "reason": reason},
        )

    if len(text) < MIN_LENGTH:
        refuse("short")
    if len(text) > MAX_LENGTH:
        refuse("long")
    folded = text.casefold()
    name = username.casefold()
    if (
        len(set(folded)) < MIN_DIFFERENT
        or folded.startswith(_COMMON)
        or (name and folded.replace(name, "", 1).strip("0123456789._-!@#") == "")
    ):
        refuse("common")


def one_time_password() -> str:
    """12 random characters in three groups ("abcd-efgh-jkmn"): about 59 bits, and it is only good for some days."""
    groups = ("".join(secrets.choice(_ONE_TIME_ALPHABET) for _ in range(4)) for _ in range(3))
    return "-".join(groups)
