"""Somebody saves while a backup copies the same file, which happens every 6 hours on the server (rebel-backup) and once a day in the app.
Real saves (orders, through the API), real backups in a process of their own, a file about as big as a shop's. Nobody may see an error."""

import os
import random
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import app
from db.connection import PROJECT_ROOT, get_connection, init_db
from tests.helpers import api_sale_method

PEOPLE, SAVES = 3, 60
BACKUPS = """
import sys
from pathlib import Path
from db.backup import make_backup
db, folder, stop = map(Path, sys.argv[1:])
made = 0
while not stop.exists():
    Path(make_backup(db, backups_dir=folder)["path"]).unlink()
    made += 1
    (folder / "started").touch()
print(made)
"""


@pytest.fixture
def shop(monkeypatch):
    path = Path(os.environ["REBEL_DB"])  # a temporary file (tests/conftest.py)
    init_db(str(path))
    conn = get_connection(str(path))
    conn.execute("CREATE TABLE filler (data BLOB)")
    conn.execute("BEGIN")
    conn.executemany("INSERT INTO filler VALUES (?)", [(os.urandom(100_000),) for _ in range(100)])
    conn.execute("COMMIT")
    conn.close()
    client = TestClient(app, raise_server_exceptions=False)
    category = client.get("/categories", params={"kind": "PRODUCT"}).json()[0]["id"]
    product = client.post("/products", json={"name": "کاست", "category_id": category, "retail_price": 1000, "wholesale_price": 800})
    assert product.status_code == 201, product.text
    stocked = client.post("/adjustments", json={"item_type": "PRODUCT", "item_id": product.json()["id"], "quantity_change": 1000, "reason": "ADJUSTMENT", "unit_cost": 500})
    assert stocked.status_code == 201, stocked.text
    method = api_sale_method(client)
    body = {"channel": "WEBSITE", "items": [{"product_id": product.json()["id"], "quantity": 1, "unit_price": 1000}], "payment_method_id": method}
    return path, body


def save(body: dict) -> tuple[int, float, str]:
    """(status, seconds, what it said) of one new order."""
    started = time.monotonic()
    response = TestClient(app, raise_server_exceptions=False).post("/orders", json=body)
    return response.status_code, time.monotonic() - started, response.text[:200]


def test_nobody_sees_an_error_while_backups_run(shop, tmp_path):
    path, body = shop
    stop, folder = tmp_path / "stop", tmp_path / "copies"
    backups = subprocess.Popen([sys.executable, "-c", BACKUPS, str(path), str(folder), str(stop)], cwd=PROJECT_ROOT,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    answers, pages = [], []

    def person(seed: int):
        pause = random.Random(seed)
        for _ in range(SAVES):
            answers.append(save(body))
            pages.append(TestClient(app, raise_server_exceptions=False).get("/products").status_code)  # and looks at a page
            time.sleep(pause.random() / 20)

    try:
        while not (folder / "started").exists() and backups.poll() is None:
            time.sleep(0.05)
        people = [threading.Thread(target=person, args=(n,)) for n in range(PEOPLE)]
        for thread in people:
            thread.start()
        for thread in people:
            thread.join()
    finally:
        stop.touch()
        made, errors = backups.communicate(timeout=120)
    slowest = max(seconds for _, seconds, _ in answers)
    print(f"{len(answers)} saves, {made.strip()} backups, slowest save {slowest:.2f} s")
    refused = [answer for answer in answers if answer[0] != 201]
    assert not refused, f"{len(refused)} of {len(answers)} saves failed: {refused[:2]}"
    assert slowest < 20 and set(pages) == {200}
    assert backups.returncode == 0 and int(made) >= 3, errors
    conn = get_connection(str(path))
    assert conn.execute("SELECT COUNT(*), COUNT(DISTINCT invoice_number) FROM orders").fetchone()[:] == (PEOPLE * SAVES, PEOPLE * SAVES)
    conn.close()


def reading(path: Path, seconds: float) -> threading.Thread:
    """What a backup does to the others: it reads the file in one go, for `seconds` (a slow disk, a big file)."""
    ready = threading.Event()

    def read():
        conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, isolation_level=None)
        conn.execute("BEGIN")
        conn.execute("SELECT COUNT(*) FROM orders").fetchone()
        ready.set()
        time.sleep(seconds)
        conn.execute("COMMIT")
        conn.close()

    thread = threading.Thread(target=read)
    thread.start()
    assert ready.wait(10)
    return thread


def test_a_save_waits_for_a_very_slow_backup(shop):
    path, body = shop
    backup = reading(path, 6.5)
    code, seconds, text = save(body)
    backup.join()
    assert code == 201 and seconds > 5, text


def test_two_people_who_save_at_once_during_a_backup_both_succeed(shop):
    path, body = shop
    backup, answers = reading(path, 1.5), []
    people = [threading.Thread(target=lambda: answers.append(save(body))) for _ in range(4)]
    for thread in people:
        thread.start()
        time.sleep(0.1)
    for thread in [*people, backup]:
        thread.join()
    assert [code for code, _, _ in answers] == [201] * 4, answers
