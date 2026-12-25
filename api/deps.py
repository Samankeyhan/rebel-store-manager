"""`db_path()` reads `REBEL_DB` (default `data/shop.db`); `get_db()` opens one connection per request and closes it after.
A GET gets a read-only connection (`PRAGMA query_only`): a route that writes on a GET fails instead of changing data behind the
role check (api/auth.py), which lets every logged-in user read."""

import os
from typing import Iterator

import sqlite3

from fastapi import Request

from api.access import SAFE_METHODS
from db.connection import get_connection


def db_path() -> str:
    """The database the API serves: $REBEL_DB, default data/shop.db."""
    return os.environ.get("REBEL_DB", "data/shop.db")


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path())
    if request.method in SAFE_METHODS:
        conn.execute("PRAGMA query_only = ON")
    try:
        yield conn
    finally:
        conn.close()
