"""Customer-facing Persian RTL A4 invoice for an order (rendered for any status; a VOIDED order is marked «باطل» with its replacement's number). Shows only what the customer pays: item prices, line discounts, the order discount («تخفیف کل فاکتور», one row after the items' sum, its percent and reason in small print under it), shipping charge, total. A line's share of the order discount is not printed: line totals are before it.
Never postage, packaging, fees, unit cost or COGS. Amounts are integer Rial, converted for display only via `db/currency.py`.
Pages: the footer band (the logo and the page number) is reserved on every page; the table header repeats on each page; the totals and the thank-you line are only on the last page; «صفحه ۱ از ۲» shows only with two or more pages. A short invoice is one page. `_plan_pages` decides the rows of each page before anything is drawn. Long product names wrap. The date is the local day, Jalali, in Persian digits («۷ آذر ۱۴۰۵»); an order that waited for materials also shows the day it was made («تاریخ ثبت سفارش») when that differs."""

import sqlite3
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from config.store_info import (
    FOOTER_PATH,
    LOGO_PATH,
    STORE_ADDRESS,
    STORE_NAME,
    STORE_PHONE,
)
from db import jalali
from db.currency import currency_label, format_display_number, get_display_currency
from db.orders import get_order
from db.timeutil import local_day

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FONTS_DIR = PROJECT_ROOT / "fonts"

PAGE_MARGIN = 50
LINE_HEIGHT = 16
TABLE_ROW_HEIGHT = 18
LOGO_MAX_HEIGHT = 48
FOOTER_MAX_HEIGHT = 70
FOOTER_ABOVE_MARGIN = 14
HEADER_LOGO_TO_NAME_GAP = 22
HEADER_TEXT_GAP = 20
HEADER_BOTTOM_GAP = 28
NAME_LINE_HEIGHT = 14  # a product name that wraps: each further line
FOOTER_GAP = 14  # between the last table / totals line and the footer band
PAGE_NUMBER_Y = 40  # baseline of «صفحه ۱ از ۲», below the footer logo
CONTINUATION_GAP = LINE_HEIGHT * 2  # under the invoice number on pages 2, 3, ...
# Below the last row: the rule, subtotal, shipping (if any), the total and the thank-you line (see _draw_totals_section).
TOTALS_NEED = 88
TOTALS_NEED_WITH_SHIPPING = 106

# The order discount adds its row, and its percent / reason in small print (each line of it).
ORDER_DISCOUNT_NEED = TABLE_ROW_HEIGHT
NOTE_LINE_HEIGHT = 13
AMOUNT_GAP = 8  # between a label of the totals and the amount column

ORDER_DISCOUNT_LABEL = "تخفیف کل فاکتور:"

THANK_YOU_TEXT = "با تشکر از خرید شما"
THANK_YOU_HEART = "\u2764"  # ❤ (U+2764); ❤️+VS16 leaves a tofu box in Helvetica
THANK_YOU_HEART_FONT = "Helvetica"
THANK_YOU_HEART_GAP = 5
THANK_YOU_HEART_COLOR = colors.HexColor("#E53935")

PERSIAN_DIGIT_MAP = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
JALALI_MONTHS = (
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
)
# U+066B ARABIC DECIMAL SEPARATOR, the Persian decimal mark.
PERSIAN_DECIMAL_MARK = "٫"

CHANNEL_LABELS = {
    "INSTAGRAM": "اینستاگرام",
    "WEBSITE": "وبسایت",
    "WHOLESALE": "عمده‌فروشی",
    "IN_PERSON": "حضوری",
    "OTHER": "سایر",
}

# Column right edges (points from left origin).
# Physical left-to-right on page: جمع | قیمت واحد | تعداد | نام محصول
# The two amount columns were moved right for the Toman decimal («٫۵»): at
# 10pt Vazir the widest realistic amount, «۹۹,۹۹۹,۹۹۹٫۵ تومان», is 77.5pt, so a
# line total starting at 128 stays inside the 50pt page margin and a unit
# price ending at 215 keeps a gap of >= 9pt from the line-total column.
COL_LINE_TOTAL = 128
COL_UNIT_PRICE = 215
COL_QUANTITY = 268
COL_PRODUCT = 545
PRODUCT_NAME_GAP = 55
PRODUCT_NAME_MAX_WIDTH = COL_PRODUCT - COL_QUANTITY - PRODUCT_NAME_GAP

_fonts_registered = False


def _register_fonts() -> None:
    global _fonts_registered
    if _fonts_registered:
        return
    pdfmetrics.registerFont(
        TTFont("Vazir", str(FONTS_DIR / "Vazirmatn-Regular.ttf"))
    )
    pdfmetrics.registerFont(
        TTFont("Vazir-Bold", str(FONTS_DIR / "Vazirmatn-Bold.ttf"))
    )
    _fonts_registered = True


def prepare_persian(text: str) -> str:
    reshaped = arabic_reshaper.reshape(text)
    return get_display(reshaped)


def format_amount(rial: int, currency: str) -> str:
    """An integer Rial amount in the display currency, Persian digits and unit;
    Toman shows one decimal digit (after «٫») only when the Rial amount is not
    a multiple of 10: (1800000, "TOMAN") -> "۱۸۰,۰۰۰ تومان",
    (1800005, "TOMAN") -> "۱۸۰,۰۰۰٫۵ تومان", (1800005, "RIAL") -> "۱,۸۰۰,۰۰۵ ریال"."""
    formatted = format_display_number(rial, currency, decimal_mark=PERSIAN_DECIMAL_MARK)
    return formatted.translate(PERSIAN_DIGIT_MAP) + " " + currency_label(currency)


def _channel_label(channel: str) -> str:
    return CHANNEL_LABELS.get(channel, channel)


def _line_total(item) -> int:
    return item["list_price"] - item["discount_amount"]


def _resolve_output_dir(output_dir: str) -> Path:
    path = Path(output_dir)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def jalali_date_text(day) -> str:
    """A calendar day as «۷ آذر ۱۴۰۵»: Jalali, Persian digits, the month's name."""
    jy, jm, jd = jalali.to_jalali(day)
    return f"{jd} {JALALI_MONTHS[jm - 1]} {jy}".translate(PERSIAN_DIGIT_MAP)


def _width(text: str, font: str, size: int) -> float:
    return pdfmetrics.stringWidth(prepare_persian(text), font, size)


def _wrap_name(text: str, font: str, size: int, max_width: float) -> list[str]:
    """The product name split into lines (logical order, each fits `max_width` once shaped): at spaces, and inside a
    word only when that one word is wider than the column. Never cut short with an ellipsis."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if _width(candidate, font, size) <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
        while _width(word, font, size) > max_width and len(word) > 1:
            cut = len(word) - 1
            while cut > 1 and _width(word[:cut], font, size) > max_width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    if current or not lines:
        lines.append(current)
    return lines


def _draw_persian_right(
    c: canvas.Canvas,
    x: float,
    y: float,
    text: str,
    *,
    font: str = "Vazir",
    size: int = 11,
) -> None:
    c.setFont(font, size)
    c.drawRightString(x, y, prepare_persian(text))


def _draw_thank_you_line(
    c: canvas.Canvas,
    right: float,
    y: float,
    *,
    size: int = 11,
) -> None:
    """Draw the thank-you phrase in Vazir and a heart in Helvetica (separate fonts)."""
    persian = prepare_persian(THANK_YOU_TEXT)
    c.setFont("Vazir", size)
    c.drawRightString(right, y, persian)

    persian_width = pdfmetrics.stringWidth(persian, "Vazir", size)
    heart_x = right - persian_width - THANK_YOU_HEART_GAP
    c.setFont(THANK_YOU_HEART_FONT, size)
    c.setFillColor(THANK_YOU_HEART_COLOR)
    c.drawRightString(heart_x, y, THANK_YOU_HEART)
    c.setFillColor(colors.black)


def _draw_amount_right(
    c: canvas.Canvas,
    x: float,
    y: float,
    amount: int,
    currency: str,
    *,
    font: str = "Vazir",
    size: int = 11,
) -> None:
    _draw_persian_right(c, x, y, format_amount(amount, currency), font=font, size=size)


def _draw_store_header(c: canvas.Canvas, right: float, y: float) -> float:
    logo_path = PROJECT_ROOT / LOGO_PATH
    if logo_path.is_file():
        img = ImageReader(str(logo_path))
        img_w, img_h = img.getSize()
        scale = LOGO_MAX_HEIGHT / img_h
        draw_w = img_w * scale
        draw_h = img_h * scale
        c.drawImage(
            img,
            right - draw_w,
            y - draw_h,
            width=draw_w,
            height=draw_h,
            mask="auto",
        )
        y -= draw_h + HEADER_LOGO_TO_NAME_GAP

    _draw_persian_right(c, right, y, STORE_NAME, font="Vazir-Bold", size=14)
    y -= HEADER_TEXT_GAP

    if STORE_ADDRESS:
        _draw_persian_right(c, right, y, STORE_ADDRESS)
        y -= HEADER_TEXT_GAP

    if STORE_PHONE:
        _draw_persian_right(c, right, y, STORE_PHONE)

    return y - HEADER_BOTTOM_GAP


def _footer_image(page_width: float):
    """(image, width, height) of the footer logo as drawn, or None when there is no footer file."""
    footer_path = PROJECT_ROOT / FOOTER_PATH
    if not footer_path.is_file():
        return None
    usable_width = page_width - 2 * PAGE_MARGIN
    img = ImageReader(str(footer_path))
    img_w, img_h = img.getSize()
    scale = min(FOOTER_MAX_HEIGHT / img_h, usable_width / img_w)
    return img, img_w * scale, img_h * scale


def _content_bottom(page_width: float) -> float:
    """The lowest baseline the table, the totals and the thank-you line may use on any page: the top of the
    footer logo, and a gap above it."""
    footer = _footer_image(page_width)
    top = PAGE_MARGIN + FOOTER_ABOVE_MARGIN + (footer[2] if footer else 0)
    return top + FOOTER_GAP


def _draw_footer(c: canvas.Canvas, page_width: float) -> None:
    footer = _footer_image(page_width)
    if footer is None:
        return
    img, draw_w, draw_h = footer
    c.drawImage(
        img,
        (page_width - draw_w) / 2,
        PAGE_MARGIN + FOOTER_ABOVE_MARGIN,
        width=draw_w,
        height=draw_h,
        mask="auto",
    )


def _draw_page_number(c: canvas.Canvas, page_width: float, number: int, total: int) -> None:
    text = f"صفحه {number} از {total}".translate(PERSIAN_DIGIT_MAP)
    c.setFont("Vazir", 9)
    c.drawCentredString(page_width / 2, PAGE_NUMBER_Y, prepare_persian(text))


def _draw_table_header(c: canvas.Canvas, y: float) -> float:
    c.setFont("Vazir-Bold", 10)
    c.drawRightString(COL_PRODUCT, y, prepare_persian("نام محصول"))
    c.drawRightString(COL_QUANTITY, y, prepare_persian("تعداد"))
    c.drawRightString(COL_UNIT_PRICE, y, prepare_persian("قیمت واحد"))
    c.drawRightString(COL_LINE_TOTAL, y, prepare_persian("جمع"))
    y -= 6
    c.line(PAGE_MARGIN, y, COL_PRODUCT + 10, y)
    return y - TABLE_ROW_HEIGHT


def _name_lines(item) -> list[str]:
    return _wrap_name(item["product_name"], "Vazir", 10, PRODUCT_NAME_MAX_WIDTH)


def _row_extent(item, name_lines: list[str]) -> tuple[float, float]:
    """(how far the cursor moves down for the row, how far its lowest baseline is below the row's first baseline)."""
    after_name = (len(name_lines) - 1) * NAME_LINE_HEIGHT + TABLE_ROW_HEIGHT
    if item["discount_amount"] > 0:
        return after_name + LINE_HEIGHT, after_name
    return after_name, after_name - TABLE_ROW_HEIGHT


def _plan_pages(
    items: list, first_y: float, later_y: float, bottom: float, totals_need: float
) -> list[tuple[list, bool]]:
    """[(rows, has_totals)] per page. `first_y` / `later_y` is where the first row's baseline goes on page 1 / pages
    2, 3, ...; no baseline goes below `bottom`; the totals block (and the thank-you line) needs `totals_need` below
    the last row's cursor and is only on the last page: it gets a page of its own when it does not fit."""
    pages: list[list] = [[]]
    y = first_y
    for item in items:
        lines = _name_lines(item)
        advance, lowest = _row_extent(item, lines)
        if y - lowest < bottom and pages[-1]:
            pages.append([])
            y = later_y
        pages[-1].append((item, lines))
        y -= advance
    if y - totals_need < bottom:
        pages.append([])
    return [(rows, number == len(pages) - 1) for number, rows in enumerate(pages)]


def _draw_line_item(c: canvas.Canvas, item, name_lines: list[str], y: float, currency: str) -> float:
    c.setFont("Vazir", 10)
    for number, line in enumerate(name_lines):
        c.drawRightString(COL_PRODUCT, y - number * NAME_LINE_HEIGHT, prepare_persian(line))

    qty_text = prepare_persian(str(item["quantity"]))
    c.drawRightString(COL_QUANTITY, y, qty_text)

    # The list unit price, never a discounted one: the discount has its own line.
    _draw_amount_right(c, COL_UNIT_PRICE, y, item["list_unit_price"], currency, size=10)
    _draw_amount_right(c, COL_LINE_TOTAL, y, _line_total(item), currency, size=10)

    y -= (len(name_lines) - 1) * NAME_LINE_HEIGHT + TABLE_ROW_HEIGHT

    if item["discount_amount"] > 0:
        reason = item["discount_reason"] or ""
        discount_label = f"تخفیف: {format_amount(item['discount_amount'], currency)}"
        if reason:
            discount_label += f" ({reason})"
        _draw_persian_right(c, COL_PRODUCT, y, discount_label, size=9)
        y -= LINE_HEIGHT

    return y


def percent_text(bps: int) -> str:
    """Basis points as a percent in Persian digits: 1000 -> «۱۰٪», 1250 -> «۱۲٫۵٪»."""
    whole, rest = divmod(bps, 100)
    decimals = f"{PERSIAN_DECIMAL_MARK}{rest:02d}".rstrip("0") if rest else ""
    return f"{whole}{decimals}٪".translate(PERSIAN_DIGIT_MAP)


def _order_discount_notes(discount: dict | None) -> list[str]:
    """The small print under the order discount: its percent and its reason, wrapped, never cut short."""
    if discount is None:
        return []
    percent = percent_text(discount["percent_bps"]) if discount["percent_bps"] is not None else None
    text = " - ".join(part for part in (percent, discount["reason"]) if part)
    return _wrap_name(text, "Vazir", 9, COL_PRODUCT - PAGE_MARGIN) if text else []


def _totals_need(order) -> float:
    need = TOTALS_NEED_WITH_SHIPPING if order["shipping_charge"] > 0 else TOTALS_NEED
    if order["order_discount"] is not None:
        need += ORDER_DISCOUNT_NEED + NOTE_LINE_HEIGHT * len(_order_discount_notes(order["order_discount"]))
    return need


def _draw_totals_section(
    c: canvas.Canvas,
    order,
    items: list,
    final_total: int,
    y: float,
    currency: str,
) -> float:
    y -= LINE_HEIGHT
    c.line(PAGE_MARGIN, y, COL_PRODUCT + 10, y)
    y -= TABLE_ROW_HEIGHT

    discount = order["order_discount"]
    amount_right = COL_PRODUCT - 80
    if discount is not None:  # its label is longer than the others: the whole column of amounts moves with it
        amount_right = min(amount_right, COL_PRODUCT - _width(ORDER_DISCOUNT_LABEL, "Vazir-Bold", 10) - AMOUNT_GAP)

    subtotal = sum(_line_total(item) for item in items)
    _draw_persian_right(c, COL_PRODUCT, y, "جمع اقلام:", font="Vazir-Bold", size=10)
    _draw_amount_right(c, amount_right, y, subtotal, currency, size=10)
    y -= TABLE_ROW_HEIGHT

    if discount is not None:
        _draw_persian_right(c, COL_PRODUCT, y, ORDER_DISCOUNT_LABEL, font="Vazir-Bold", size=10)
        _draw_amount_right(c, amount_right, y, discount["amount"], currency, size=10)
        for note in _order_discount_notes(discount):
            y -= NOTE_LINE_HEIGHT
            _draw_persian_right(c, COL_PRODUCT, y, note, size=9)
        y -= TABLE_ROW_HEIGHT

    if order["shipping_charge"] > 0:
        _draw_persian_right(
            c, COL_PRODUCT, y, "هزینه ارسال:", font="Vazir-Bold", size=10
        )
        _draw_amount_right(
            c, amount_right, y, order["shipping_charge"], currency, size=10
        )
        y -= TABLE_ROW_HEIGHT

    y -= 4
    _draw_persian_right(
        c, COL_PRODUCT, y, "مبلغ نهایی:", font="Vazir-Bold", size=13
    )
    _draw_amount_right(
        c, amount_right, y, final_total, currency, font="Vazir-Bold", size=13
    )
    return y - LINE_HEIGHT * 2


def generate_invoice_pdf(
    conn: sqlite3.Connection,
    order_id: int,
    output_dir: str = "invoices",
) -> str:
    """Generate a Persian RTL invoice PDF for an order. Returns the file path."""
    _register_fonts()

    try:
        order_data = get_order(conn, order_id)
    except ValueError:
        raise ValueError(f"Order with id {order_id} does not exist")

    order = order_data["order"]
    items = order_data["items"]
    final_total = order_data["customer_total"]
    currency = get_display_currency(conn)

    out_dir = _resolve_output_dir(output_dir)
    invoice_number = order["invoice_number"]
    if invoice_number:
        filename = f"invoice_{invoice_number}.pdf"
    else:
        filename = f"invoice_order_{order_id}.pdf"
    filepath = out_dir / filename

    page_width, page_height = A4
    right = page_width - PAGE_MARGIN
    c = canvas.Canvas(str(filepath), pagesize=A4)

    y = page_height - PAGE_MARGIN
    y = _draw_store_header(c, right, y)

    invoice_num = invoice_number or "-"
    _draw_persian_right(
        c, right, y, f"شماره فاکتور: {invoice_num}", font="Vazir-Bold", size=11
    )
    y -= LINE_HEIGHT

    if order["status"] == "VOIDED":
        # A sale entered by mistake (accounting-rules section 20): still printable, clearly marked.
        mark = "این فاکتور باطل شده است"
        if order["replaced_by_invoice_number"]:
            mark += f" — فاکتور جایگزین: {order['replaced_by_invoice_number']}"
        _draw_persian_right(c, right, y, mark, font="Vazir-Bold", size=11)
        y -= LINE_HEIGHT

    order_day = jalali_date_text(local_day(order["order_date"], conn))
    _draw_persian_right(c, right, y, f"تاریخ: {order_day}")
    y -= LINE_HEIGHT
    # An order that waited for materials (accounting-rules section 25) was made on an earlier day than it is booked.
    sale_day = local_day(order["ordered_at"], conn) if order.get("ordered_at") else None
    if sale_day is not None and sale_day != local_day(order["order_date"], conn):
        _draw_persian_right(c, right, y, f"تاریخ ثبت سفارش: {jalali_date_text(sale_day)}")
        y -= LINE_HEIGHT
    y -= LINE_HEIGHT * 0.5

    customer_name = order["customer_name"]
    if customer_name:
        _draw_persian_right(c, right, y, f"مشتری: {customer_name}")
        y -= LINE_HEIGHT

    channel = _channel_label(order["channel"])
    _draw_persian_right(c, right, y, f"کانال فروش: {channel}")
    y -= LINE_HEIGHT * 2

    y = _draw_table_header(c, y)

    # Everything that goes on each page is decided here, before page 1 is finished (it carries «از N»).
    later_start = page_height - PAGE_MARGIN - CONTINUATION_GAP
    later_y = later_start - 6 - TABLE_ROW_HEIGHT  # where _draw_table_header leaves the cursor
    pages = _plan_pages(items, y, later_y, _content_bottom(page_width), _totals_need(order))

    for number, (rows, has_totals) in enumerate(pages, start=1):
        if number > 1:
            c.showPage()
            _draw_persian_right(
                c, right, page_height - PAGE_MARGIN, f"شماره فاکتور: {invoice_num}", font="Vazir-Bold", size=11
            )
            y = _draw_table_header(c, later_start)
        for item, name_lines in rows:
            y = _draw_line_item(c, item, name_lines, y, currency)
        if has_totals:
            y = _draw_totals_section(c, order, items, final_total, y, currency)
            _draw_thank_you_line(c, right, y)
        _draw_footer(c, page_width)
        if len(pages) > 1:
            _draw_page_number(c, page_width, number, len(pages))

    c.save()
    return str(filepath)
