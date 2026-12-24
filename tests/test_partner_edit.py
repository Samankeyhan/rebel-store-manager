"""Editing a partner's name, phone and notes, and reactivating an inactive one (accounting-rules section 11)."""

import pytest
from fastapi.testclient import TestClient

from api.deps import get_db
from api.main import app
from db.audit import list_audit_log
from db.connection import get_connection, init_db
from db.errors import ConflictError, ErrorCode, NotFoundError, ValidationError
from db.partner_shares import list_share_sets
from db.partners import add_partner, deactivate_partner, get_partner, reactivate_partner, update_partner


def make(conn, name="Sara", **fields):
    return add_partner(conn, name, 10, **fields)


def test_edit_changes_only_what_is_sent_and_clears_blanks(test_db):
    pid = make(test_db, phone="0912", notes="first")
    update_partner(test_db, pid, name="  Sara   B  ")
    after = get_partner(test_db, pid)
    assert (after["name"], after["phone"], after["notes"]) == ("Sara B", "0912", "first")
    update_partner(test_db, pid, phone="   ", notes=None)
    after = get_partner(test_db, pid)
    assert (after["name"], after["phone"], after["notes"]) == ("Sara B", None, None)


def test_a_name_another_partner_has_is_refused_in_any_spelling(test_db):
    make(test_db, "علی")
    pid = make(test_db, "Sara")
    with pytest.raises(ConflictError) as caught:
        update_partner(test_db, pid, name="علي")  # Arabic yeh: the same name
    assert caught.value.code == ErrorCode.NAME_DUPLICATE
    assert get_partner(test_db, pid)["name"] == "Sara"
    update_partner(test_db, pid, name="SARA")  # her own name in another case is fine
    assert get_partner(test_db, pid)["name"] == "SARA"


def test_refusals(test_db):
    pid = make(test_db)
    with pytest.raises(ValidationError):
        update_partner(test_db, pid, name="   ")
    with pytest.raises(ValidationError):
        update_partner(test_db, pid, current_percentage=50)
    with pytest.raises(NotFoundError):
        update_partner(test_db, 999, name="x")
    with pytest.raises(NotFoundError):
        reactivate_partner(test_db, 999)


def test_reactivating_gives_no_share_and_is_logged(test_db):
    pid = make(test_db)
    deactivate_partner(test_db, pid)
    sets_before = list_share_sets(test_db)
    reactivate_partner(test_db, pid)
    assert get_partner(test_db, pid)["is_active"] == 1
    assert list_share_sets(test_db) == sets_before
    operations = {row["operation"] for row in list_audit_log(test_db, entity_type="partners", limit=50)["items"]}
    assert "reactivate_partner" in operations


@pytest.fixture
def client(tmp_path):
    path = str(tmp_path / "partners.db")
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
    pid = client.post("/partners", json={"name": "Sara", "current_percentage": 10}).json()["id"]
    edited = client.patch(f"/partners/{pid}", json={"phone": "0912", "notes": "n"})
    assert edited.status_code == 200 and (edited.json()["phone"], edited.json()["name"]) == ("0912", "Sara")
    assert client.patch(f"/partners/{pid}", json={"name": None}).status_code == 422
    assert client.patch(f"/partners/{pid}", json={"email": "a@b.c"}).status_code == 422
    client.post(f"/partners/{pid}/deactivate")
    back = client.post(f"/partners/{pid}/reactivate")
    assert back.status_code == 200 and back.json()["is_active"] == 1
    assert client.post("/partners/999/reactivate").status_code == 404
