import assert from "node:assert/strict"
import { test } from "node:test"
import { initialState, moneyBlocked, orderTotal, reducer, buildOrderBody } from "../components/record-sale/state.ts"
import { correctionPrefill } from "./order-correction.ts"
import { fullEditBody } from "./order-edit.ts"
import {
  NO_ORDER_DISCOUNT, lineReasonBody, orderDiscountAmount, orderDiscountForm, orderDiscountRequest, percentInvalid, percentOf,
} from "./order-discount.ts"

const amount = (n, over = {}) => ({ ...NO_ORDER_DISCOUNT, open: true, amount: n, ...over })
const percent = (text, over = {}) => ({ ...NO_ORDER_DISCOUNT, open: true, mode: "percent", percentText: text, ...over })

test("the percent rounds half-even to the Rial, exactly as db/order_discount.py", () => {
  assert.equal(percentOf(5_840_005, 1000), 584_000) // 584,000.5
  assert.equal(percentOf(5_840_015, 1000), 584_002) // 584,001.5
  assert.equal(percentOf(9_007_199_254_740_991, 10_000), 9_007_199_254_740_991)
  assert.equal(percentOf(-5, 1000), 0)
})

test("an amount is the default; the percent takes Persian digits and two decimals", () => {
  assert.equal(NO_ORDER_DISCOUNT.mode, "amount")
  assert.equal(orderDiscountAmount(amount(100_000), 5), 100_000)
  assert.equal(orderDiscountAmount(percent("۱۲٫۵"), 1_000_000), 125_000)
  assert.equal(orderDiscountAmount({ ...amount(100_000), open: false }, 5), 0)
  for (const text of ["101", "10,5", "abc", "-1", "1.234"]) assert.equal(percentInvalid(percent(text)), true, text)
  for (const text of ["", "0", "100", "10"]) assert.equal(percentInvalid(percent(text)), false, text)
})

test("the request: amount or percent, a preset or a typed reason, nothing for zero", () => {
  assert.deepEqual(orderDiscountRequest(amount(5, { reasonId: 2 })), { amount: 5, reason_id: 2 })
  assert.deepEqual(orderDiscountRequest(percent("10", { reason: " دوست " })), { percent_bps: 1000, reason: "دوست" })
  assert.deepEqual(orderDiscountRequest(amount(5)), { amount: 5 })
  for (const form of [NO_ORDER_DISCOUNT, amount(0, { reasonId: 1 }), percent(""), percent("0")]) assert.equal(orderDiscountRequest(form), null)
  assert.deepEqual(lineReasonBody(0, { reasonId: 3, reason: "" }), { discount_reason: null })
  assert.deepEqual(lineReasonBody(5, { reasonId: 3, reason: "" }), { discount_reason: null, discount_reason_id: 3 })
})

test("a stored discount reads into the form and back unchanged", () => {
  for (const stored of [
    { amount: 584_000, percent_bps: 1250, reason_id: 2, reason: "بلک فرایدی" },
    { amount: 584_000, percent_bps: null, reason_id: null, reason: "دوست" },
  ]) {
    const back = orderDiscountRequest(orderDiscountForm(stored))
    assert.deepEqual(back, stored.percent_bps ? { percent_bps: 1250, reason_id: 2 } : { amount: 584_000, reason: "دوست" })
  }
  assert.equal(orderDiscountForm(null).open, false)
})

const METHOD = { kind: "method", method: { id: 1, name: "Test cash", is_active: 1 } }
const CATALOG = { settings: { default_shipping_charge: 1_800_000, channels: { WEBSITE: { applies_shipping_charge: 1 } } } }

function sale() {
  let s = reducer(initialState(1), { type: "pickProduct", key: 1, product: { id: 7, retail_price: 1_000_000, wholesale_price: 1 } })
  s = reducer(s, { type: "line", key: 1, patch: { qty: 2, discountOpen: true, discount: 500_000, discountReasonId: 4 } })
  return s
}

test("the sale form: the percent is of the items after their discounts, never of the shipping", () => {
  let s = reducer(sale(), { type: "orderDiscount", patch: { open: true, mode: "percent", percentText: "10", reasonId: 2 } })
  assert.equal(orderTotal(s, CATALOG), 1_500_000 - 150_000 + 1_800_000)
  const body = buildOrderBody(s, METHOD, "2026-10-06")
  assert.deepEqual(body.order_discount, { percent_bps: 1000, reason_id: 2 })
  assert.equal(body.items[0].discount_reason_id, 4)
  s = reducer(s, { type: "orderDiscount", patch: { percentText: "10x" } })
  assert.equal(moneyBlocked(s), true)
  assert.throws(() => buildOrderBody(s, METHOD, "2026-10-06"))
  // Removing it drops the bad text, an inexact amount and the reason.
  s = reducer(reducer(s, { type: "moneyInvalid", field: "orderDiscount", invalid: true }), { type: "orderDiscount", patch: { open: false } })
  assert.equal(moneyBlocked(s), false)
  assert.deepEqual(s.orderDiscount, NO_ORDER_DISCOUNT)
  assert.equal("order_discount" in buildOrderBody(s, METHOD, "2026-10-06"), false)
})

test("the edit sends the discount only when it changed, null to remove it", () => {
  const lines = [{ productId: 1, qty: 1, unitPrice: 5, discount: 0, discountReason: "", discountReasonId: null }]
  const base = {
    orderDay: "2026-10-25", paid: true, paidDay: "2026-10-25", methodId: 3, shipping: 0, postage: 0, kitId: null, lines,
    manualFee: null, reference: "", customerName: "", notes: "", orderDiscount: { percent_bps: 1000, reason_id: 2 },
  }
  assert.deepEqual(fullEditBody(base, { ...base, orderDiscount: { percent_bps: 1000, reason_id: 2 } }), {})
  // Only the lines moved: the server computes the percent again, the fixed amount stays.
  assert.equal("order_discount" in fullEditBody(base, { ...base, lines: [{ ...lines[0], qty: 2 }] }), false)
  assert.deepEqual(fullEditBody(base, { ...base, orderDiscount: null, manualFee: 7 }), { order_discount: null, transaction_fee: 7 })
  assert.deepEqual(fullEditBody(base, { ...base, orderDiscount: { percent_bps: 1000 } }), { order_discount: { percent_bps: 1000 } })
  // Another preset on a line is a change of the lines.
  const discounted = [{ ...lines[0], discount: 1, discountReasonId: 1 }]
  const other = fullEditBody({ ...base, lines: discounted }, { ...base, lines: [{ ...discounted[0], discountReasonId: 2 }] })
  assert.equal(other.items[0].discount_reason_id, 2)
})

test("an order's preset reasons are read as presets, not as typed text", () => {
  const order = { channel: "WEBSITE", customer_name: null, shipping_charge: 0, packaging_kit_id: null, payment_method_id: 1,
    payment_reference: null, status: "PAID", paid_date: null, notes: null,
    order_discount: { amount: 5, percent_bps: null, reason_id: 9, reason: "غیرفعال‌شده" } }
  const items = [{ product_id: 7, quantity: 1, list_unit_price: 9, discount_amount: 1, discount_reason: "خرید اول", discount_reason_id: 1 }]
  const p = correctionPrefill({ order, items }, "2026-10-10")
  assert.deepEqual([p.lines[0].discountReasonId, p.lines[0].discountReason], [1, ""])
  assert.deepEqual([p.orderDiscount.reasonId, p.orderDiscount.reason, p.orderDiscount.amount], [9, "", 5])
})

test("a stored percent is shown in Persian digits and reads back as the same percent", () => {
  for (const bps of [1000, 1250, 1205, 10000]) {
    const form = orderDiscountForm({ amount: 1, percent_bps: bps, reason_id: null, reason: null })
    assert.doesNotMatch(form.percentText, /[0-9.]/)
    assert.equal(orderDiscountRequest(form).percent_bps, bps)
  }
})
