"""The HTTP contract of loans (accounting-rules section 27): preview, create, pay, edit, delete, the error envelope with its details,
the linked expense in /expenses, and the loan lines of the money position."""

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from api.main import app
from api.schemas.errors import ErrorEnvelope

ENVELOPE = TypeAdapter(ErrorEnvelope)
TERMS = {"principal": 600_000_000, "installment_count": 18, "installment_amount": 40_000_000, "first_due_day": "2026-12-22"}


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _error(response):
    ENVELOPE.validate_python(response.json())
    return response.json()["error"]


def _create(client, **extra):
    response = client.post("/loans", json={"lender": "بانک نمونه", "received_day": "2026-12-01", **TERMS, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def test_preview_is_read_only_and_exact(client):
    response = client.post("/loans/preview", json={**TERMS, "upfront_fee": 6_000_000, "deposit_amount": 30_000_000})
    assert response.status_code == 200
    body = response.json()
    assert (body["received_into_bank"], body["total_interest"], body["total_to_repay"]) == (564_000_000, 120_000_000, 720_000_000)
    assert body["implied_annual_rate_bps"] == 2393 and len(body["schedule"]) == 18
    assert sum(r["interest"] for r in body["schedule"]) == 120_000_000
    assert client.get("/loans").json() == []


def test_create_pay_and_read_back(client):
    loan = _create(client, upfront_fee=6_000_000)
    assert loan["remaining_principal"] == 600_000_000 and loan["fee_expense_id"] is not None
    suggestion = client.post(f"/loans/{loan['id']}/payments/suggest", json={"kind": "INSTALLMENT"}).json()
    assert (suggestion["amount"], suggestion["principal_part"], suggestion["interest_part"]) == (40_000_000, 28_036_259, 11_963_741)
    paid = client.post(f"/loans/{loan['id']}/payments", json={"payment_day": "2026-12-05"})
    assert paid.status_code == 201 and paid.json()["interest_part"] == 11_963_741
    after = client.get(f"/loans/{loan['id']}").json()
    assert after["remaining_principal"] == 571_963_741 and after["installments_paid"] == 1
    assert after["schedule"][0]["status"] == "PAID" and after["schedule"][0]["payment_id"] == paid.json()["id"]
    listing = client.get("/loans").json()
    assert [row["id"] for row in listing] == [loan["id"]] and "schedule" not in listing[0]


def test_the_expense_of_a_loan_is_listed_and_cannot_be_changed(client):
    loan = _create(client, upfront_fee=6_000_000)
    expenses = client.get("/expenses").json()
    assert [(e["amount"], e["loan_id"], e["category_name"]) for e in expenses] == [(6_000_000, loan["id"], "سود و کارمزد وام")]
    for response in (client.patch(f"/expenses/{expenses[0]['id']}", json={"amount": 1}), client.delete(f"/expenses/{expenses[0]['id']}")):
        assert response.status_code == 409
        error = _error(response)
        assert error["code"] == "EXPENSE_FROM_LOAN" and error["details"] == {"loan_id": loan["id"]}


def test_typed_split_edit_and_delete_of_a_payment(client):
    loan = _create(client)
    payment = client.post(
        f"/loans/{loan['id']}/payments",
        json={"payment_day": "2026-12-05", "principal_part": 28_000_000, "interest_part": 12_000_000},
    ).json()
    assert payment["amount"] == 40_000_000
    edited = client.patch(f"/loan-payments/{payment['id']}", json={"principal_part": 27_000_000, "interest_part": 13_000_000})
    assert edited.status_code == 200 and edited.json()["interest_part"] == 13_000_000
    assert client.get("/expenses").json()[0]["amount"] == 13_000_000
    assert client.delete(f"/loan-payments/{payment['id']}").status_code == 204
    assert client.get("/expenses").json() == []
    assert client.delete(f"/loans/{loan['id']}").status_code == 204
    assert client.get(f"/loans/{loan['id']}").status_code == 404


def test_refusals_carry_their_details(client):
    loan = _create(client)
    exceeded = client.post(f"/loans/{loan['id']}/payments", json={"payment_day": "2026-12-05", "kind": "EXTRA", "amount": 700_000_000})
    assert exceeded.status_code == 409
    assert _error(exceeded)["code"] == "LOAN_PRINCIPAL_EXCEEDED" and _error(exceeded)["details"] == {
        "loan_id": loan["id"], "remaining": 600_000_000}
    early = client.post(f"/loans/{loan['id']}/payments", json={"payment_day": "2026-11-30"})
    assert _error(early)["code"] == "LOAN_PAYMENT_BEFORE_RECEIVED"
    client.post(f"/loans/{loan['id']}/payments", json={"payment_day": "2026-12-05"})
    blocked = client.delete(f"/loans/{loan['id']}")
    assert blocked.status_code == 409
    assert _error(blocked)["code"] == "LOAN_HAS_PAYMENTS" and _error(blocked)["details"]["payment_count"] == 1
    terms = client.patch(f"/loans/{loan['id']}", json={"installment_amount": 50_000_000})
    assert _error(terms)["code"] == "LOAN_HAS_PAYMENTS"
    assert client.patch(f"/loans/{loan['id']}", json={"lender": "بانک دیگر"}).json()["lender"] == "بانک دیگر"


def test_money_must_be_integer_rial_and_unknown_fields_are_refused(client):
    for body in (
        {**TERMS, "principal": 600_000_000.5, "lender": "x", "received_day": "2026-12-01"},
        {**TERMS, "lender": "x", "received_day": "2026-12-01", "surprise": 1},
        {**TERMS, "installment_count": 0, "lender": "x", "received_day": "2026-12-01"},
    ):
        assert client.post("/loans", json=body).status_code == 422


def test_due_soon_and_deposit_release(client):
    loan = _create(client, deposit_amount=30_000_000, first_due_day="2026-12-10")
    due = client.get("/loans/due-soon").json()
    assert [d["loan_id"] for d in due] == [loan["id"]] and due[0]["overdue"] is True
    released = client.post(f"/loans/{loan['id']}/release-deposit", json={"day": "2026-12-10"}).json()
    assert released["deposit_held"] == 0 and released["deposit_released_day"] == "2026-12-10"
    assert client.post(f"/loans/{loan['id']}/release-deposit", json={"day": None}).json()["deposit_held"] == 30_000_000
