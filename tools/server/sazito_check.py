"""Tries the Sazito key the way the app uses it, and prints one word: OK, or why not (the codes of api/sazito_client.py). `rebel-sazito`
runs it as the app's user, with the settings handed over by systemd; it has no other way in, prints no value and changes nothing."""

import sys

from api.sazito_client import ConfError, SazitoClient, SazitoError, read_conf


def main() -> int:
    try:
        conf = read_conf()
        if conf is None:
            print("NOT_SET_UP")
            return 1
        SazitoClient(conf).check_key()
    except (ConfError, SazitoError) as error:
        print(error.code if isinstance(error, SazitoError) else "BAD_SETTINGS")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
