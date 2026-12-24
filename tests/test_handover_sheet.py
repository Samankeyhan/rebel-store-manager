"""The consignment hand-over sheet (pdf/handover_sheet.py): what it shows, what it never shows, its pages, long names and
the cancelled mark. Fictional data."""

import re

import pdfplumber
import pytest

from db.consignees import add_consignee
from db.consignments import cancel_handover, record_handover
from db.errors import NotFoundError
from db.products import add_product
from pdf.handover_sheet import generate_handover_pdf
from pdf.invoice import PERSIAN_DIGIT_MAP, format_amount, prepare_persian as T
from tests.helpers import cat

COST = 777_770  # a cost that no price or total below can contain
RETAIL = 2_000_000
PRICE = 1_400_000  # 30% off retail


@pytest.fixture
def consignee(test_db):
    return add_consignee(test_db, "Fictional Consignee", default_discount_bps=3000)


def _handover(conn, consignee_id, count=1, names=None, quantity=2, **extra):
    lines = []
    for number in range(count):
        name = names[number] if names else f"Fictional record {number + 1}"
        product = add_product(conn, name, cat(conn, "VINYL"), RETAIL, 2000)
        conn.execute("UPDATE products SET current_stock = 10, unit_cost = ? WHERE id = ?", (COST, product))
        lines.append({"product_id": product, "quantity": quantity})
    conn.commit()
    return record_handover(conn, consignee_id, lines, **extra)


def _pages(conn, tmp_path, consignment_id):
    path = generate_handover_pdf(conn, consignment_id, output_dir=str(tmp_path / "sheets"))
    assert path.endswith(".pdf")
    with pdfplumber.open(path) as pdf:
        return [page.extract_text() or "" for page in pdf.pages]


def _times(text, name):
    return len(re.findall(re.escape(name) + r"(?!\d)", text))


def _text(value):
    """The number as the extracted text holds it."""
    return str(value).translate(PERSIAN_DIGIT_MAP)


def _amount(rial):
    return format_amount(rial, "TOMAN").split(" ")[0]


def test_the_sheet_shows_the_number_day_consignee_lines_totals_and_signature_boxes(test_db, tmp_path, consignee):
    handover = _handover(test_db, consignee, count=2, quantity=3, handover_date="2026-03-05", notes="internal note")
    (text,) = _pages(test_db, tmp_path, handover)
    for expected in (
        "CON-000001", "Fictional Consignee", "Fictional record 1", "Fictional record 2",
        T("رسید تحویل امانی"), T("قیمت امانی"), T("اسفند"), T("امضای تحویل‌دهنده"), T("امضای تحویل‌گیرنده"),
        _amount(PRICE), _amount(3 * PRICE), _amount(6 * PRICE), _text(6),
    ):
        assert expected in text, expected
    assert "internal note" not in text
    assert T("باطل") not in text
    assert T("صفحه") not in text


def test_no_cost_and_no_retail_price_appears(test_db, tmp_path, consignee):
    (text,) = _pages(test_db, tmp_path, _handover(test_db, consignee, quantity=2))
    for hidden in (_amount(COST), _amount(2 * COST), _amount(RETAIL), _amount(2 * RETAIL), T("بها")):
        assert hidden not in text, hidden


def test_a_long_handover_repeats_the_header_and_signs_on_the_last_page_only(test_db, tmp_path, consignee):
    pages = _pages(test_db, tmp_path, _handover(test_db, consignee, count=60, quantity=1))
    assert len(pages) >= 2
    for number, text in enumerate(pages, start=1):
        assert T("نام محصول") in text and "CON-000001" in text
        assert T(f"صفحه {number} از {len(pages)}".translate(PERSIAN_DIGIT_MAP)) in text
        assert (T("امضای تحویل‌گیرنده") in text) == (number == len(pages))
    shown = "\n".join(pages)
    for number in range(1, 61):
        assert _times(shown, f"Fictional record {number}") == 1, number


@pytest.mark.parametrize("count", range(22, 34))
def test_the_signature_boxes_never_reach_the_footer(test_db, tmp_path, consignee, count):
    handover = _handover(test_db, consignee, count=count, quantity=1)
    path = generate_handover_pdf(test_db, handover, output_dir=str(tmp_path / "sheets"))
    with pdfplumber.open(path) as pdf:
        last = pdf.pages[-1]
        footer_top = min(im["top"] for im in last.images if im["bottom"] > float(last.height) - 150)
        boxes = [r for r in last.rects if r["height"] > 50]
        assert len(boxes) == 2
        assert all(box["bottom"] <= footer_top for box in boxes)
        assert all(box["x0"] >= 49 and box["x1"] <= float(last.width) - 39 for box in boxes)


def test_long_names_wrap_and_are_never_cut(test_db, tmp_path, consignee):
    name = " ".join(f"word{i}" for i in range(40))
    long_consignee = add_consignee(test_db, " ".join(f"shop{i}" for i in range(30)))
    (text,) = _pages(test_db, tmp_path, _handover(test_db, long_consignee, names=[name]))
    for i in (0, 20, 39):
        assert f"word{i}" in text
    assert "shop0" in text and "shop29" in text
    assert "…" not in text


def test_a_cancelled_handover_is_marked_on_every_page(test_db, tmp_path, consignee):
    handover = _handover(test_db, consignee, count=60, quantity=1)
    cancel_handover(test_db, handover, "entered twice")
    pages = _pages(test_db, tmp_path, handover)
    assert T("این تحویل باطل شده است") in pages[0]
    assert all(T("باطل") in text for text in pages)


def test_an_unknown_handover_is_not_found(test_db, tmp_path):
    with pytest.raises(NotFoundError):
        generate_handover_pdf(test_db, 999, output_dir=str(tmp_path))
