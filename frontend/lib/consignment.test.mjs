// Run with `npm test` (node --test; Node 22 strips the .ts types itself).
import { test } from "node:test"
import assert from "node:assert/strict"
import {
  bpsToPercentText,
  blockerAsError,
  classifyConsignmentError,
  clampQuantity,
  defaultUnitPrice,
  lineAmount,
  percentTextToBps,
} from "./consignment.ts"

test("percentTextToBps: 0 to 100 with at most two decimals, nothing rounded, ambiguity refused", () => {
  assert.equal(percentTextToBps("30"), 3000)
  assert.equal(percentTextToBps("۳۰"), 3000)
  assert.equal(percentTextToBps("٣٠"), 3000)
  assert.equal(percentTextToBps("12.5"), 1250)
  assert.equal(percentTextToBps("۱۲٫۵"), 1250)
  assert.equal(percentTextToBps("12.05"), 1205)
  assert.equal(percentTextToBps("0"), 0)
  assert.equal(percentTextToBps("100"), 10000)
  assert.equal(percentTextToBps(" 7 "), 700)
  for (const bad of ["", "abc", "100.01", "101", "-5", "12.345", "1,5", "1/2", "12.", ".5", "1e2"]) {
    assert.equal(percentTextToBps(bad), null, bad)
  }
})

test("bpsToPercentText is the inverse for what a field shows", () => {
  assert.equal(bpsToPercentText(3000), "30")
  assert.equal(bpsToPercentText(1250), "12.5")
  assert.equal(bpsToPercentText(1205), "12.05")
  assert.equal(bpsToPercentText(0), "0")
  assert.equal(bpsToPercentText(10000), "100")
  for (const bps of [0, 1, 50, 1205, 3333, 9999, 10000]) assert.equal(percentTextToBps(bpsToPercentText(bps)), bps)
})

test("defaultUnitPrice mirrors db/consignments.default_unit_price exactly (half-even to the Rial)", () => {
  assert.equal(defaultUnitPrice(5_900_000, 3000), 4_130_000) // the worked example
  assert.equal(defaultUnitPrice(3005, 3000), 2104) // 2103.5 -> even
  assert.equal(defaultUnitPrice(3015, 3000), 2110) // 2110.5 -> even
  assert.equal(defaultUnitPrice(3000, 3000), 2100)
  assert.equal(defaultUnitPrice(3000, 0), 3000)
  assert.equal(defaultUnitPrice(3000, 10000), 0)
  assert.equal(defaultUnitPrice(1, 5000), 0) // 0.5 -> 0 (even)
  assert.equal(defaultUnitPrice(3, 5000), 2) // 1.5 -> 2 (even)
  assert.equal(defaultUnitPrice(Number.MAX_SAFE_INTEGER, 0), Number.MAX_SAFE_INTEGER) // exact at the top of the range
  assert.equal(defaultUnitPrice(Number.MAX_SAFE_INTEGER + 1, 0), null)
  assert.equal(defaultUnitPrice(-1, 3000), null)
  assert.equal(defaultUnitPrice(1000, 10001), null)
  assert.equal(defaultUnitPrice(1000.5, 3000), null)
})

test("lineAmount is exact and refuses a product beyond the safe range", () => {
  assert.equal(lineAmount(4, 4_130_000), 16_520_000)
  assert.equal(lineAmount(0, 5), 0)
  assert.equal(lineAmount(1_000_000, Number.MAX_SAFE_INTEGER), null)
})

test("clampQuantity keeps a typed count between 0 and what is out", () => {
  assert.equal(clampQuantity(3, 5), 3)
  assert.equal(clampQuantity(9, 5), 5)
  assert.equal(clampQuantity(-2, 5), 0)
  assert.equal(clampQuantity(2.7, 5), 2)
  assert.equal(clampQuantity(Number.NaN, 5), 0)
})

test("classifyConsignmentError reads the code and details, never the message", () => {
  const e = (code, details = {}, status = 409) => ({ status, code, details })
  assert.deepEqual(classifyConsignmentError(e("CONSIGNEE_INACTIVE")), { kind: "consignee_inactive" })
  assert.deepEqual(classifyConsignmentError(e("CONSIGNMENT_QUANTITY_EXCEEDS_OUT", { index: 1, out: 2, product_name: "X" })), {
    kind: "exceeds_out", index: 1, out: 2, productName: "X",
  })
  assert.deepEqual(classifyConsignmentError(e("CONSIGNMENT_DATE_BEFORE_HANDOVER", { handover_date: "2026-10-10", index: 0 }, 422)), {
    kind: "date_before_handover", handoverDate: "2026-10-10", index: 0,
  })
  assert.deepEqual(classifyConsignmentError(e("CONSIGNMENT_HAS_ACTIVITY", { returns: 1, sales: 2 })), { kind: "has_activity", returns: 1, sales: 2 })
  assert.deepEqual(classifyConsignmentError(e("STOCKTAKE_AFTER_HANDOVER", { item_name: "P", stocktake_date: "2026-11-01" })), {
    kind: "stocktake_after", itemName: "P", date: "2026-11-01",
  })
  assert.deepEqual(classifyConsignmentError(e("CONSIGNMENT_SALE_HAS_PAYMENTS", { paid: 5, payment_ids: [1] })), { kind: "sale_has_payments", paid: 5 })
  assert.deepEqual(classifyConsignmentError(e("CONSIGNEE_PAYMENT_EXCEEDS_BALANCE", { balance: 9 })), { kind: "payment_exceeds_balance", balance: 9 })
  assert.deepEqual(classifyConsignmentError(e("CONSIGNEE_PAYMENT_EXCEEDS_DUE", { due: 4 })), { kind: "payment_exceeds_due", due: 4 })
  assert.deepEqual(classifyConsignmentError(e("CONSIGNEE_PAYMENT_BEFORE_SALE", { sale_date: "2026-11-05" }, 422)), {
    kind: "payment_before_sale", saleDate: "2026-11-05",
  })
  assert.deepEqual(classifyConsignmentError(e("PERIOD_ALREADY_DISTRIBUTED", { date: "2026-11-10" })), { kind: "period_distributed", date: "2026-11-10" })
  assert.deepEqual(classifyConsignmentError(e("INSUFFICIENT_STOCK", { item_name: "Paper" })), { kind: "insufficient_stock", itemName: "Paper" })
  assert.deepEqual(classifyConsignmentError(e("CONSIGNMENT_ORDER_LOCKED", { order_id: 1, action: "edit" })), { kind: "order_locked" })
  assert.deepEqual(classifyConsignmentError(e("DATE_IN_FUTURE", { today: "x" }, 422)), { kind: "date_in_future" })
  assert.deepEqual(classifyConsignmentError(e(null, {}, 404)), { kind: "not_found" })
  assert.deepEqual(classifyConsignmentError(e("CONFLICT")), { kind: "other" })
  // a message never decides
  assert.deepEqual(classifyConsignmentError({ status: 409, code: null, details: {}, message: "CONSIGNEE_INACTIVE" }), { kind: "other" })
})

test("blockerAsError turns a preview blocker into the error it stands for", () => {
  const err = blockerAsError({ code: "CONSIGNMENT_LINE_MISMATCH", details: { index: 2, consignment_line_id: 7 } })
  assert.deepEqual(classifyConsignmentError(err), { kind: "line_mismatch", index: 2 })
})
