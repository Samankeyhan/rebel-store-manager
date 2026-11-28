"""Invoice pages (pdf/invoice.py): a long invoice paginates (the footer band is reserved on every page, the table header
repeats, the totals and the thank-you line are only on the last page, «صفحه ۱ از ۲» shows with two or more pages), a
short one stays one page; long product names wrap; the date is the local day in Jalali. Fictional data."""

import re
from pathlib import Path

import pdfplumber
import pytest

from db.orders import record_order
from db.products import add_product
from pdf import invoice as invoice_module
from pdf.invoice import generate_invoice_pdf, jalali_date_text
from tests.helpers import cat, sale_method

FOOTER_ASSET = Path(__file__).resolve().parent.parent / "assets" / "footer.png"


def _order_with_lines(conn, count, names=None, shipping=170_000, postage=0, fee=0, prefix="Fictional record", **kwargs):
    lines = []
    for number in range(count):
        name = names[number] if names else f"{prefix} {number + 1}"
        product_id = add_product(conn, name, cat(conn, "VINYL"), 3000, 2000)
        conn.execute("UPDATE products SET current_stock = 10, unit_cost = 500 WHERE id = ?", (product_id,))
        lines.append({"product_id": product_id, "quantity": 1, "unit_price": 1_200_000 + number})
    conn.commit()
    return record_order(
        conn, "INSTAGRAM", lines, customer_name="Fictional Customer", shipping_charge=shipping,
        postage_cost=postage, transaction_fee=fee, payment_method_id=sale_method(conn), **kwargs,
    )


def _times(text, name):
    """How often a product name is shown ("record 1" is not "record 10")."""
    return len(re.findall(re.escape(name) + r"(?!\d)", text))


def _make(conn, tmp_path, order_id):
    return generate_invoice_pdf(conn, order_id, output_dir=str(tmp_path / "invoices"))


def _pages(path):
    with pdfplumber.open(path) as pdf:
        return [
            {
                "text": page.extract_text() or "",
                "chars": [dict(ch) for ch in page.chars],
                "images": [dict(im) for im in page.images],
                "lines": [dict(ln) for ln in page.lines],
                "height": float(page.height),
            }
            for page in pdf.pages
        ]


def _band_top(page):
    """The top (pdfplumber y, down from the page top) of the footer logo on this page."""
    assert len(page["images"]) >= 1, "the footer logo must be on every page"
    return min(im["top"] for im in page["images"] if im["bottom"] > page["height"] - 150)


def _page_number_chars(page):
    return [ch for ch in page["chars"] if ch["top"] > page["height"] - 60]


def _body_chars(page):
    return [ch for ch in page["chars"] if ch["top"] <= page["height"] - 60]


T = invoice_module.prepare_persian
TOTAL_MARK = T("مبلغ نهایی")
THANKS_MARK = T("با تشکر از خرید شما")
HEADER_MARK = T("نام محصول")


def _assert_clear_of_the_footer(page):
    top = _band_top(page)
    for ch in _body_chars(page):
        # No text of the table, the totals or the thank-you line reaches the footer logo.
        assert ch["bottom"] <= top, (ch["text"], ch["bottom"], top)


def test_the_footer_asset_the_tests_rely_on_is_in_the_repo():
    assert FOOTER_ASSET.is_file()


def test_a_short_invoice_is_one_page_without_a_page_number(test_db, tmp_path):
    pages = _pages(_make(test_db, tmp_path, _order_with_lines(test_db, 1)))
    assert len(pages) == 1
    page = pages[0]
    assert "صفحه" not in page["text"] and T("صفحه") not in page["text"]
    assert _page_number_chars(page) == []
    assert TOTAL_MARK in page["text"] and THANKS_MARK in page["text"] and HEADER_MARK in page["text"]
    _assert_clear_of_the_footer(page)


def test_a_25_line_invoice_paginates_with_the_totals_clear_of_the_footer(test_db, tmp_path):
    pages = _pages(_make(test_db, tmp_path, _order_with_lines(test_db, 25)))
    assert len(pages) == 2
    for page in pages:
        _assert_clear_of_the_footer(page)
        assert HEADER_MARK in page["text"]  # the table header repeats
    first, last = pages
    assert TOTAL_MARK not in first["text"] and THANKS_MARK not in first["text"]
    assert TOTAL_MARK in last["text"] and THANKS_MARK in last["text"]
    # Every line is on exactly one page.
    shown = "\n".join(p["text"] for p in pages)
    for number in range(1, 26):
        assert _times(shown, f"Fictional record {number}") == 1, number


def test_page_numbers_read_page_n_of_m_in_persian_digits(test_db, tmp_path):
    pages = _pages(_make(test_db, tmp_path, _order_with_lines(test_db, 25)))
    assert T("صفحه ۱ از ۲") in pages[0]["text"]
    assert T("صفحه ۲ از ۲") in pages[1]["text"]
    # Below the footer logo, not over it.
    for page in pages:
        band_bottom = max(im["bottom"] for im in page["images"] if im["bottom"] > page["height"] - 150)
        number = _page_number_chars(page)
        assert number and min(ch["top"] for ch in number) >= band_bottom


def test_a_60_line_invoice_takes_three_or_more_pages_each_clear_of_the_footer(test_db, tmp_path):
    pages = _pages(_make(test_db, tmp_path, _order_with_lines(test_db, 60)))
    assert len(pages) >= 3
    for number, page in enumerate(pages, start=1):
        _assert_clear_of_the_footer(page)
        assert HEADER_MARK in page["text"]
        assert T(f"صفحه {number} از {len(pages)}".translate(invoice_module.PERSIAN_DIGIT_MAP)) in page["text"]
        assert (TOTAL_MARK in page["text"]) == (number == len(pages))
        assert (THANKS_MARK in page["text"]) == (number == len(pages))
    shown = "\n".join(p["text"] for p in pages)
    for number in (1, 30, 60):
        assert _times(shown, f"Fictional record {number}") == 1


def test_the_table_header_rule_is_drawn_on_every_page(test_db, tmp_path):
    pages = _pages(_make(test_db, tmp_path, _order_with_lines(test_db, 25)))
    for page in pages:
        rules = [ln for ln in page["lines"] if abs(ln["x0"] - invoice_module.PAGE_MARGIN) < 1]
        assert rules, "a header rule on each page"


def _plain_items(count):
    return [
        {"product_name": f"Item {n}", "discount_amount": 0, "discount_reason": None, "quantity": 1,
         "list_price": 1, "list_unit_price": 1}
        for n in range(count)
    ]


def test_the_plan_gives_totals_a_page_of_their_own_when_they_do_not_fit(test_db):
    bottom = invoice_module._content_bottom(invoice_module.A4[0])
    first_y, later_y = 520.0, 736.0
    shapes = {
        count: [(len(rows), has_totals) for rows, has_totals in
                invoice_module._plan_pages(_plain_items(count), first_y, later_y, bottom, invoice_module.TOTALS_NEED)]
        for count in range(1, 40)
    }
    # One page while the rows and the totals fit; then rows alone on page 1 and the totals alone on page 2.
    assert shapes[1] == [(1, True)]
    alone = [count for count, shape in shapes.items() if len(shape) == 2 and shape[1] == (0, True)]
    assert alone, "some row count fills page 1 and leaves only the totals for page 2"
    for count in alone:
        assert shapes[count][0] == (count, False)
    # The totals are on the last page only, and every row is planned exactly once.
    for count, shape in shapes.items():
        assert [has for _, has in shape] == [False] * (len(shape) - 1) + [True]
        assert sum(rows for rows, _ in shape) == count


def test_totals_alone_on_the_last_page_come_with_the_header_and_clear_of_the_footer(test_db, tmp_path):
    found = None
    for count in range(8, 30):
        pages = _pages(_make(test_db, tmp_path, _order_with_lines(test_db, count, prefix=f"Batch{count} record")))
        if len(pages) == 2 and "record" not in pages[1]["text"]:
            found = pages
            break
    assert found is not None, "some row count leaves only the totals for page 2"
    first, last = found
    assert TOTAL_MARK in last["text"] and THANKS_MARK in last["text"] and HEADER_MARK in last["text"]
    assert TOTAL_MARK not in first["text"]
    for page in found:
        _assert_clear_of_the_footer(page)


# ----------------------------------------------------------------- long names wrap


def test_a_long_product_name_wraps_instead_of_being_cut(test_db, tmp_path):
    name = " ".join(["Wolfgang"] * 14)
    order_id = _order_with_lines(test_db, 1, names=[name])
    page = _pages(_make(test_db, tmp_path, order_id))[0]
    assert "…" not in page["text"]
    assert page["text"].count("Wolfgang") == 14
    tops = {round(ch["top"]) for ch in page["chars"] if ch["text"] == "W"}
    assert len(tops) >= 2, "the name takes more than one line"
    _assert_clear_of_the_footer(page)


def test_a_single_word_wider_than_the_column_is_broken_not_cut(test_db, tmp_path):
    name = "W" * 70
    page = _pages(_make(test_db, tmp_path, _order_with_lines(test_db, 1, names=[name])))[0]
    assert "…" not in page["text"]
    assert page["text"].count("W") >= 70


def test_wrap_name_keeps_every_word_and_fits_the_column():
    lines = invoice_module._wrap_name(
        "Black Sabbath Heaven and Hell deluxe edition remastered " * 3, "Vazir", 10, invoice_module.PRODUCT_NAME_MAX_WIDTH
    )
    assert len(lines) >= 2
    assert " ".join(lines).split() == ("Black Sabbath Heaven and Hell deluxe edition remastered " * 3).split()
    for line in lines:
        assert invoice_module._width(line, "Vazir", 10) <= invoice_module.PRODUCT_NAME_MAX_WIDTH + 0.01
    assert invoice_module._wrap_name("short", "Vazir", 10, 222) == ["short"]


def test_a_wrapped_row_and_a_discount_line_move_the_next_row_down(test_db, tmp_path):
    long = " ".join(["Wolfgang"] * 14)
    order_id = _order_with_lines(test_db, 2, names=[long, "Qqqq"])
    page = _pages(_make(test_db, tmp_path, order_id))[0]
    first = [ch["top"] for ch in page["chars"] if ch["text"] == "W"]
    second = [ch["top"] for ch in page["chars"] if ch["text"] == "Q"]
    assert second and max(first) < min(second)


# ----------------------------------------------------------------- the date


def test_the_date_is_jalali_with_persian_digits(test_db, tmp_path):
    order_id = _order_with_lines(test_db, 1, order_date="2026-11-28")
    text = _pages(_make(test_db, tmp_path, order_id))[0]["text"]
    assert T("تاریخ: ۷ آذر ۱۴۰۵") in text
    assert "2026-11-28" not in text


def test_the_date_is_the_local_day_not_the_utc_one(test_db, tmp_path):
    order_id = _order_with_lines(test_db, 1, order_date="2026-11-28")
    # 20:30 UTC on the 28th is already 00:00 on the 29th in Tehran (UTC+3:30).
    test_db.execute("UPDATE orders SET order_date = '2026-11-28 20:30:00' WHERE id = ?", (order_id,))
    test_db.commit()
    text = _pages(_make(test_db, tmp_path, order_id))[0]["text"]
    assert T("تاریخ: ۸ آذر ۱۴۰۵") in text
    assert T("تاریخ: ۷ آذر ۱۴۰۵") not in text


@pytest.mark.parametrize(
    "day, expected",
    [("2026-03-21", "۱ فروردین ۱۴۰۵"), ("2026-11-22", "۱ آذر ۱۴۰۵"), ("2027-03-20", "۲۹ اسفند ۱۴۰۵")],
)
def test_jalali_date_text(day, expected):
    from datetime import date

    assert jalali_date_text(date.fromisoformat(day)) == expected


# ----------------------------------------------------------------- what an invoice never shows stays hidden


def test_a_paginated_invoice_still_shows_no_postage_fee_or_cost(test_db, tmp_path):
    order_id = _order_with_lines(test_db, 25, postage=88_888, fee=77_777)
    pages = _pages(_make(test_db, tmp_path, order_id))
    shown = "\n".join(p["text"] for p in pages)
    for hidden in ("۸۸۸۸۸", "۷۷۷۷۷"):
        assert hidden not in shown
