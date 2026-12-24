"""Renaming a product, material (STOCK or SERVICE) or packaging kit (accounting-rules section 16): history is linked
by id, so figures stay the same, and an invoice printed again shows the new name."""

import pdfplumber
import pytest
from fastapi.testclient import TestClient

from api.deps import get_db
from api.main import app
from db.audit import list_audit_log
from db.connection import get_connection, init_db
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.materials import add_material, get_material, update_material
from db.orders import record_order
from db.packaging import create_kit, get_kit, rename_kit
from db.products import add_product, get_product, rename_product
from db.reports import get_product_performance, get_profit_and_loss
from pdf.invoice import generate_invoice_pdf
from tests.helpers import cat, sale_method


def make_product(conn, name):
    return add_product(conn, name, cat(conn, "VINYL"), 3000, 2000)


def make_each(conn, name):
    """The three renamable things, each as (rename function, row reader, id)."""
    return [
        (rename_product, get_product, make_product(conn, name)),
        (lambda c, i, n: update_material(c, i, name=n), get_material, add_material(conn, name, "STOCK", 10, "piece", 1)),
        (rename_kit, get_kit, create_kit(conn, name)),
    ]


def test_each_type_takes_a_new_name_in_stored_form(test_db):
    for rename, read, item_id in make_each(test_db, "Old"):
        rename(test_db, item_id, "  New   علي ")
        assert read(test_db, item_id)["name"] == "New علی"


def test_a_service_can_be_renamed(test_db):
    service = add_material(test_db, "Printing", "SERVICE", 10)
    update_material(test_db, service, name="Screen printing")
    assert get_material(test_db, service)["name"] == "Screen printing"


def test_a_taken_name_is_refused_in_any_spelling(test_db):
    for rename, read, item_id in make_each(test_db, "Mine"):
        first = read(test_db, item_id)
        other_id = None
        if rename is rename_product:
            other_id = make_product(test_db, "نیم‌بوت ۲")
        elif rename is rename_kit:
            other_id = create_kit(test_db, "نیم‌بوت ۲")
        else:
            other_id = add_material(test_db, "نیم‌بوت ۲", "STOCK", 10, "piece", 1)
        with pytest.raises(ConflictError) as caught:
            rename(test_db, item_id, "نیمبوت 2")  # no half-space, Latin digit: the same name
        assert caught.value.code == ErrorCode.NAME_DUPLICATE
        assert caught.value.details["existing_id"] == other_id
        assert read(test_db, item_id)["name"] == first["name"]
        rename(test_db, item_id, "MINE")  # its own name in another case is fine
        assert read(test_db, item_id)["name"] == "MINE"


def test_empty_names_and_unknown_ids_are_refused(test_db):
    for rename, _read, item_id in make_each(test_db, "Thing"):
        for bad in ("   ", "", None):
            with pytest.raises(ValidationError):
                rename(test_db, item_id, bad)
        with pytest.raises((NotFoundError, ValidationError)):
            rename(test_db, 999, "x")


def test_history_reports_and_the_audit_log_after_a_rename(test_db, tmp_path):
    product = make_product(test_db, "Old record")
    test_db.execute("UPDATE products SET current_stock = 10, unit_cost = 500 WHERE id = ?", (product,))
    test_db.commit()
    order = record_order(
        test_db, "INSTAGRAM", [{"product_id": product, "quantity": 2, "unit_price": 3000}],
        customer_name="Test Customer", payment_method_id=sale_method(test_db),
    )
    profit_before = get_profit_and_loss(test_db)
    performance_before = get_product_performance(test_db)

    rename_product(test_db, product, "New record")

    assert get_profit_and_loss(test_db) == profit_before
    assert get_product_performance(test_db) == [dict(row, product_name="New record") for row in performance_before]
    path = generate_invoice_pdf(test_db, order, output_dir=str(tmp_path / "invoices"))
    with pdfplumber.open(path) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    assert "New record" in text and "Old record" not in text
    entry = list_audit_log(test_db, entity_type="products", entity_id=product, limit=5)["items"][0]
    assert entry["operation"] == "rename_product"
    assert "Old record" in str(entry) and "New record" in str(entry)


@pytest.fixture
def client(tmp_path):
    path = str(tmp_path / "rename.db")
    init_db(path)

    def open_db():
        conn = get_connection(path)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = open_db
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)


def test_the_api(client):
    category = client.post("/categories", json={"kind": "PRODUCT", "name": "Records"}).json()["id"]
    product = client.post("/products", json={"name": "A", "category_id": category, "retail_price": 10, "wholesale_price": 5}).json()["id"]
    material = client.post("/materials", json={"name": "M", "type": "STOCK", "unit": "piece", "unit_cost": 1, "initial_stock": 0}).json()["id"]
    kit = client.post("/packaging/kits", json={"name": "K"}).json()["id"]

    for url in (f"/products/{product}", f"/materials/{material}", f"/packaging/kits/{kit}"):
        renamed = client.patch(url, json={"name": "New name"})
        assert renamed.status_code == 200 and renamed.json()["name"] == "New name", url
        assert client.patch(url, json={"name": " "}).status_code == 422, url
        assert client.patch(url, json={"name": None}).status_code == 422, url
    for url in ("/products/999", "/materials/999", "/packaging/kits/999"):
        assert client.patch(url, json={"name": "x"}).status_code == 404, url
