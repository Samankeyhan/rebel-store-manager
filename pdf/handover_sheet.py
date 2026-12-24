"""The sheet that goes with a consignment hand-over (A4, RTL), printed and signed by both sides: the CON number, the day,
the consignee, each item with its quantity and consignment price, the totals and two signature boxes. A CANCELLED
hand-over is clearly marked. Never a cost, a retail price, a discount or the hand-over's note.
It shares the invoice's fonts, store header, footer band, page breaks and page numbers (pdf/invoice.py): the table header
repeats on each page, the totals and signature boxes are only on the last one."""

import sqlite3

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from db.consignments import get_handover
from db.currency import get_display_currency
from db.timeutil import parse_calendar_date
from pdf import invoice

TITLE = "رسید تحویل امانی"
CANCELLED_MARK = "این تحویل باطل شده است"
CANCELLED_SHORT = "باطل‌شده"
NUMBER_LABEL = "شماره تحویل"
DATE_LABEL = "تاریخ"
CONSIGNEE_LABEL = "تحویل‌گیرنده"
UNITS_LABEL = "تعداد کل:"
TOTAL_LABEL = "جمع کل:"
GIVER_SIGNATURE = "امضای تحویل‌دهنده"
RECEIVER_SIGNATURE = "امضای تحویل‌گیرنده"
CANCELLED_COLOR = colors.HexColor("#D21F37")

SIGNATURE_BOX_HEIGHT = 70
SIGNATURE_GAP = 30  # between the two boxes
# Below the last row: the rule, the two total lines, a gap and the signature boxes.
TOTALS_NEED = 16 + 2 * invoice.TABLE_ROW_HEIGHT + 24 + SIGNATURE_BOX_HEIGHT


def _digits(value) -> str:
    return str(value).translate(invoice.PERSIAN_DIGIT_MAP)


def _table_header(c: canvas.Canvas, y: float) -> float:
    for right, text in ((invoice.COL_PRODUCT, "نام محصول"), (invoice.COL_QUANTITY, "تعداد"),
                        (invoice.COL_UNIT_PRICE, "قیمت امانی"), (invoice.COL_LINE_TOTAL, "جمع")):
        invoice._draw_persian_right(c, right, y, text, font="Vazir-Bold", size=10)
    y -= 6
    c.line(invoice.PAGE_MARGIN, y, invoice.COL_PRODUCT + 10, y)
    return y - invoice.TABLE_ROW_HEIGHT


def _row(c: canvas.Canvas, line: dict, name_lines: list[str], y: float, currency: str) -> float:
    for number, text in enumerate(name_lines):
        invoice._draw_persian_right(c, invoice.COL_PRODUCT, y - number * invoice.NAME_LINE_HEIGHT, text, size=10)
    invoice._draw_persian_right(c, invoice.COL_QUANTITY, y, _digits(line["quantity"]), size=10)
    invoice._draw_amount_right(c, invoice.COL_UNIT_PRICE, y, line["unit_price"], currency, size=10)
    invoice._draw_amount_right(c, invoice.COL_LINE_TOTAL, y, line["line_total_price"], currency, size=10)
    return y - (len(name_lines) - 1) * invoice.NAME_LINE_HEIGHT - invoice.TABLE_ROW_HEIGHT


def _totals(c: canvas.Canvas, handover: dict, y: float, currency: str) -> None:
    right = invoice.COL_PRODUCT
    y -= invoice.LINE_HEIGHT
    c.line(invoice.PAGE_MARGIN, y, right + 10, y)
    y -= invoice.TABLE_ROW_HEIGHT
    invoice._draw_persian_right(c, right, y, UNITS_LABEL, font="Vazir-Bold", size=11)
    invoice._draw_persian_right(c, right - 80, y, _digits(handover["units"]), size=11)
    y -= invoice.TABLE_ROW_HEIGHT
    invoice._draw_persian_right(c, right, y, TOTAL_LABEL, font="Vazir-Bold", size=13)
    invoice._draw_amount_right(c, right - 80, y, handover["total_price"], currency, font="Vazir-Bold", size=13)
    y -= 24 + SIGNATURE_BOX_HEIGHT

    left, edge = invoice.PAGE_MARGIN, right + 10
    width = (edge - left - SIGNATURE_GAP) / 2
    for x, label in ((edge - width, GIVER_SIGNATURE), (left, RECEIVER_SIGNATURE)):  # the giver on the right
        c.rect(x, y, width, SIGNATURE_BOX_HEIGHT)
        invoice._draw_persian_right(c, x + width - 8, y + SIGNATURE_BOX_HEIGHT - 16, label, size=10)


def generate_handover_pdf(conn: sqlite3.Connection, consignment_id: int, output_dir: str) -> str:
    """Write the sheet of one hand-over into `output_dir`; returns the file path. 404 (NotFoundError) if unknown."""
    invoice._register_fonts()
    handover = get_handover(conn, consignment_id)
    currency = get_display_currency(conn)
    cancelled = handover["status"] == "CANCELLED"
    number = handover["consignment_number"]
    filepath = invoice._resolve_output_dir(output_dir) / f"handover_{number}.pdf"

    page_width, page_height = A4
    right = page_width - invoice.PAGE_MARGIN
    c = canvas.Canvas(str(filepath), pagesize=A4)
    y = invoice._draw_store_header(c, right, page_height - invoice.PAGE_MARGIN)

    invoice._draw_persian_right(c, right, y, TITLE, font="Vazir-Bold", size=13)
    y -= invoice.HEADER_TEXT_GAP
    if cancelled:
        c.setFillColor(CANCELLED_COLOR)
        invoice._draw_persian_right(c, right, y, CANCELLED_MARK, font="Vazir-Bold", size=15)
        c.setFillColor(colors.black)
        y -= invoice.HEADER_TEXT_GAP
    invoice._draw_persian_right(c, right, y, f"{NUMBER_LABEL}: {number}", font="Vazir-Bold", size=11)
    y -= invoice.LINE_HEIGHT
    day = invoice.jalali_date_text(parse_calendar_date(handover["handover_day"]))
    invoice._draw_persian_right(c, right, y, f"{DATE_LABEL}: {day}")
    y -= invoice.LINE_HEIGHT
    name_width = right - invoice.PAGE_MARGIN
    for text in invoice._wrap_name(f"{CONSIGNEE_LABEL}: {handover['consignee_name']}", "Vazir", 11, name_width):
        invoice._draw_persian_right(c, right, y, text)
        y -= invoice.LINE_HEIGHT
    y = _table_header(c, y - invoice.LINE_HEIGHT)

    later_start = page_height - invoice.PAGE_MARGIN - invoice.CONTINUATION_GAP
    later_y = later_start - 6 - invoice.TABLE_ROW_HEIGHT  # where _table_header leaves the cursor
    rows = [{**line, "discount_amount": 0} for line in handover["lines"]]  # the invoice's planner, no discount rows
    pages = invoice._plan_pages(rows, y, later_y, invoice._content_bottom(page_width), TOTALS_NEED)

    continuation = f"{NUMBER_LABEL}: {number}" + (f" — {CANCELLED_SHORT}" if cancelled else "")
    for page, (page_rows, has_totals) in enumerate(pages, start=1):
        if page > 1:
            c.showPage()
            invoice._draw_persian_right(c, right, page_height - invoice.PAGE_MARGIN, continuation,
                                        font="Vazir-Bold", size=11)
            y = _table_header(c, later_start)
        for line, name_lines in page_rows:
            y = _row(c, line, name_lines, y, currency)
        if has_totals:
            _totals(c, handover, y, currency)
        invoice._draw_footer(c, page_width)
        if len(pages) > 1:
            invoice._draw_page_number(c, page_width, page, len(pages))

    c.save()
    return str(filepath)
