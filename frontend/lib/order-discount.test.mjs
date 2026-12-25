import assert from "node:assert/strict"
import { test } from "node:test"
import { initialState, moneyBlocked, orderTotal, reducer, buildOrderBody } from "../components/record-sale/state.ts"
import { correctionPrefill } from "./order-correction.ts"
import { fullEditBody } from "./order-edit.ts"
import {
  NO_ORDER_DISCOUNT, capPercentText, defaultForm, defaultRequest, lineDefaultFill, lineReasonBody, orderDefaultFill, sameDefault, orderDiscountAmount, orderDiscountForm, orderDiscountRequest, percentInvalid, percentOf,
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

test("a typed percent above 100 becomes 100; anything else stays as typed", () => {
  for (const text of ["101", "۱۵۰", "1000", "100.5", "۱۰۰٫۰۱", "٢٠٠"]) assert.deepEqual(capPercentText(text), { text: "۱۰۰", capped: true }, text)
  for (const text of ["", "۱۰۰", "100", "12.5", "۱۲٫", "abc", "-200"]) assert.deepEqual(capPercentText(text), { text, capped: false }, text)
})

const TEN = { amount: null, percent_bps: 1000 }
const SIXTY = { amount: 600_000, percent_bps: null }

test("a reason's default fills the order discount's type and value, never above the items", () => {
  assert.deepEqual(orderDefaultFill(TEN, 500_000), { mode: "percent", percentText: "۱۰" })
  assert.deepEqual(orderDefaultFill(SIXTY, 5_000_000), { mode: "amount", amount: 600_000 })
  assert.deepEqual(orderDefaultFill(SIXTY, 500_000), { mode: "amount", amount: 500_000 })
  assert.deepEqual(orderDefaultFill(SIXTY, 0), { mode: "amount", amount: 600_000 }) // no item picked yet
  assert.deepEqual([orderDefaultFill(null, 5), orderDefaultFill(undefined, 5)], [{}, {}])
  // In the form: it replaces the type and value, an inexact amount too, and can still be changed.
  let s = reducer(sale(), { type: "orderDiscount", patch: { open: true, mode: "percent", percentText: "50" } })
  s = reducer(s, { type: "orderDiscount", patch: { reasonId: 2, reason: "", ...orderDefaultFill(SIXTY, 1_500_000) } })
  assert.deepEqual(orderDiscountRequest(s.orderDiscount), { amount: 600_000, reason_id: 2 })
  s = reducer(s, { type: "moneyInvalid", field: "orderDiscount", invalid: true })
  s = reducer(s, { type: "orderDiscount", patch: orderDefaultFill(SIXTY, 1_500_000) })
  assert.equal(moneyBlocked(s), false)
  s = reducer(s, { type: "orderDiscount", patch: { amount: 7 } })
  assert.deepEqual(orderDiscountRequest(s.orderDiscount), { amount: 7, reason_id: 2 })
})

test("a line discount takes only an amount default", () => {
  assert.deepEqual(lineDefaultFill(SIXTY, 2_000_000), { discount: 600_000 })
  assert.deepEqual(lineDefaultFill(SIXTY, 200_000), { discount: 200_000 })
  assert.deepEqual([lineDefaultFill(TEN, 5), lineDefaultFill(null, 5)], [{}, {}])
  let s = reducer(sale(), { type: "moneyInvalid", field: "discount:1", invalid: true })
  s = reducer(s, { type: "line", key: 1, patch: { discountReasonId: 9, ...lineDefaultFill(TEN, 5) } })
  assert.equal(moneyBlocked(s), true) // the reason alone does not touch the amount
  s = reducer(s, { type: "line", key: 1, patch: { discountReasonId: 9, ...lineDefaultFill(SIXTY, 2_000_000) } })
  assert.deepEqual([moneyBlocked(s), s.lines[0].discount], [false, 600_000])
})

test("the default in Settings: a type needs a value above 0, and the stored one reads back unchanged", () => {
  for (const stored of [null, TEN, SIXTY, { amount: null, percent_bps: 1250 }]) assert.equal(sameDefault(defaultRequest(defaultForm(stored)), stored), true)
  assert.equal(sameDefault({ amount: 5 }, SIXTY), false)
  assert.equal(sameDefault(null, SIXTY), false)
  assert.deepEqual(defaultRequest({ mode: "percent", amount: 5, percentText: "۱۲٫۵" }), { percent_bps: 1250 })
  assert.equal(defaultRequest({ mode: "none", amount: 5, percentText: "10" }), null)
  for (const bad of [{ mode: "amount", amount: 0 }, { mode: "amount", amount: null }, { mode: "percent", percentText: "" }, { mode: "percent", percentText: "0" }])
    assert.equal(defaultRequest({ amount: 5, percentText: "", ...bad }), undefined)
})
