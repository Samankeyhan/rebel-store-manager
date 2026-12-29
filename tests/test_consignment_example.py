"""The worked example of accounting-rules section 24, in Rial (Toman = Rial / 10, display only): 10 items at a retail price
of 5,900,000 Rial (590,000 Toman) with 30% off, 6 sold, 2 returned, a lump-sum payment, then the balance."""

from db.adjustments import record_stock_adjustment
from db.consignee_payments import record_consignee_payment
from db.consignees import add_consignee
from db.consignments import (
    consignee_figures,
    get_consignment_summary,
    get_handover,
    list_sales,
    record_consignment_return,
    record_consignment_sale,
    record_handover,
)
from db.products import add_product
from db.reports import get_channel_breakdown, get_profit_and_loss
from tests.helpers import cat
from tests.test_integrity_check import run


def test_the_worked_example(test_db):
    consignee = add_consignee(test_db, "Test Consignee", default_discount_bps=3000)
    product = add_product(test_db, "Test CD", cat(test_db, "OTHER"), 5_900_000, 4_000_000)
    record_stock_adjustment(test_db, "PRODUCT", product, 15, "ADJUSTMENT", unit_cost=2_068_400)
    empty = get_profit_and_loss(test_db)

    # 1. Hand-over of 10 on day 1: price 5,900,000 x 70% = 4,130,000 (413,000 Toman); cost 2,068,400 frozen. Nothing in the P&L.
    handover = record_handover(test_db, consignee, [{"product_id": product, "quantity": 10}], handover_date="2026-11-01")
    line = get_handover(test_db, handover)["lines"][0]
    assert (line["list_unit_price"], line["unit_price"], line["unit_cost"]) == (5_900_000, 4_130_000, 2_068_400)
    assert test_db.execute("SELECT current_stock FROM products WHERE id = ?", (product,)).fetchone()[0] == 5
    assert get_profit_and_loss(test_db) == empty
    figures = consignee_figures(test_db)[consignee]
    assert figures == {"units_out": 10, "value_out_cost": 20_684_000, "value_out_price": 41_300_000, "owed": 0}

    # 2. 4 sold on day 5: revenue 16,520,000 (1,652,000 Toman), COGS 8,273,600
    sale_a = record_consignment_sale(test_db, consignee, [{"consignment_line_id": line["id"], "quantity": 4}], sale_date="2026-11-05")
    # 3. 2 sold on day 9: revenue 8,260,000, COGS 4,136,800
    sale_b = record_consignment_sale(test_db, consignee, [{"consignment_line_id": line["id"], "quantity": 2}], sale_date="2026-11-09")
    pnl = get_profit_and_loss(test_db)
    assert (pnl["total_revenue"], pnl["cogs"], pnl["gross_profit"], pnl["net_profit"], pnl["order_count"]) == (
        24_780_000, 12_410_400, 12_369_600, 12_369_600, 2)
    assert consignee_figures(test_db)[consignee]["owed"] == 24_780_000
    assert [(s["total"], s["cogs"]) for s in list_sales(test_db, consignee)] == [(16_520_000, 8_273_600), (8_260_000, 4_136_800)]

    # 4. 2 returned on day 10: stock 5 -> 7 at the frozen cost (the cost does not move); the P&L does not move either
    record_consignment_return(test_db, consignee, [{"consignment_line_id": line["id"], "quantity": 2}], return_date="2026-11-10")
    stock = test_db.execute("SELECT current_stock, unit_cost FROM products WHERE id = ?", (product,)).fetchone()
    assert tuple(stock) == (7, 2_068_400)
    assert get_profit_and_loss(test_db) == pnl
    figures = consignee_figures(test_db)[consignee]
    assert figures == {"units_out": 2, "value_out_cost": 4_136_800, "value_out_price": 8_260_000, "owed": 24_780_000}

    # 5. a lump sum of 20,000,000 on day 12, oldest first: sale A paid in full, sale B 3,480,000 of 8,260,000
    payment = record_consignee_payment(test_db, consignee, "2026-11-12", 20_000_000, "CARD")
    allocations = test_db.execute(
        "SELECT order_id, amount FROM consignee_payment_allocations WHERE payment_id = ? ORDER BY id", (payment,)).fetchall()
    assert [tuple(r) for r in allocations] == [(sale_a, 16_520_000), (sale_b, 3_480_000)]
    assert [(s["payment_status"], s["outstanding"]) for s in list_sales(test_db, consignee)] == [("PAID", 0), ("PARTIAL", 4_780_000)]

    # the balance: 24,780,000 - 20,000,000 = 4,780,000 (478,000 Toman). The payment is cash: the P&L is unchanged
    assert consignee_figures(test_db)[consignee]["owed"] == 4_780_000
    assert get_profit_and_loss(test_db) == pnl
    summary = get_consignment_summary(test_db)
    assert (summary["owed"], summary["payments_total"], summary["sales_total"], summary["units_out"]) == (
        4_780_000, 20_000_000, 24_780_000, 2)
    assert [(c["channel"], c["total_revenue"], c["total_profit"]) for c in get_channel_breakdown(test_db)] == [
        ("CONSIGNMENT", 24_780_000, 12_369_600)]
    results = run(test_db)
    assert {k: r.status for k, r in results.items() if k != "d3"} == {k: "PASS" for k in (
        "a", "b", "c", "d1", "d2", "d4", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p", "q", "r", "s", "t")}
