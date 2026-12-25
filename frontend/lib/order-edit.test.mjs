// Run with `npm test`. The order edit: locks, the changed-fields body of the full form, refusals.
import { test } from "node:test"
import assert from "node:assert/strict"
import {
  canEdit,
  editBlockerRefusal,
  editInputError,
  editLocks,
  isWaiting,
  editRefusal,
  fullEditBody,
  linesMoved,
  storedQuantities,
} from "./order-edit.ts"

const order = {
  status: "PAID",
  stock_committed: 1,
  settlement_id: null,
  payment_method_id: 3,
  payment_reference: null,
  paid_date: "2026-10-25",
  shipping_charge: 1_800_000,
  postage_cost: 1_250_000,
  customer_name: "مشتری الف",
  notes: null,
}

test("locks follow status, commit and settlement", () => {
  assert.deepEqual(editLocks(order), { none: false, money: true, postage: true, paidDate: true })
  assert.deepEqual(editLocks({ ...order, settlement_id: 4 }), { none: false, money: false, postage: true, paidDate: false })
  assert.deepEqual(editLocks({ ...order, status: "PENDING" }), { none: false, money: true, postage: true, paidDate: false })
  for (const status of ["DRAFT", "CANCELLED", "REFUNDED"]) {
    assert.deepEqual(editLocks({ ...order, status }), { none: false, money: false, postage: false, paidDate: false })
  }
  assert.equal(editLocks({ ...order, status: "VOIDED" }).none, true)
  // waiting for materials (accounting-rules section 25): amounts, lines and dates open, the postage not
  assert.deepEqual(editLocks({ ...order, stock_committed: 0 }), { none: false, money: true, postage: false, paidDate: true })
  assert.deepEqual(editLocks({ ...order, status: "PENDING", stock_committed: 0 }), { none: false, money: true, postage: false, paidDate: false })
  assert.deepEqual(editLocks({ ...order, stock_committed: 0, settlement_id: 4 }), { none: false, money: false, postage: false, paidDate: false })
  assert.equal(editLocks({ ...order, status: "DRAFT", stock_committed: 0 }).money, false)
  assert.equal(isWaiting({ status: "PAID", stock_committed: 0 }), true)
  assert.equal(isWaiting({ status: "PAID", stock_committed: 1 }), false)
  assert.equal(isWaiting({ status: "DRAFT", stock_committed: 0 }), false)
  assert.equal(canEdit({ status: "VOIDED" }), false)
  assert.equal(canEdit({ status: "CANCELLED" }), true)
})

const line = (productId, over = {}) => ({ productId, qty: 2, unitPrice: 900_000, discount: 0, discountReasonId: null, discountReason: "", ...over })
const initial = {
  orderDay: "2026-10-25", paid: true, paidDay: "2026-10-25", methodId: 3, shipping: 1_800_000, postage: 1_250_000,
  kitId: 4, lines: [line(10), line(11, { qty: 1, unitPrice: 500_000 })], manualFee: null, orderDiscount: null,
  reference: "", customerName: "مشتری الف", notes: "",
}

test("an untouched form sends nothing", () => {
  assert.deepEqual(fullEditBody(initial, { ...initial }), {})
  assert.deepEqual(fullEditBody(initial, { ...initial, customerName: "  مشتری الف " }), {})
})

test("only changed fields are sent, text trimmed and blank as null", () => {
  const form = {
    ...initial, orderDay: "2026-10-26", methodId: 1, shipping: 0, postage: 1_250_005, paidDay: "2026-10-26",
    customerName: "   ", notes: " یادداشت ", reference: " ref ",
  }
  assert.deepEqual(fullEditBody(initial, form), {
    order_date: "2026-10-26", payment_method_id: 1, paid_date: "2026-10-26", shipping_charge: 0,
    postage_cost: 1_250_005, customer_name: null, notes: "یادداشت", payment_reference: "ref",
  })
})

test("a money field with no exact amount (null) is left out", () => {
  assert.deepEqual(fullEditBody(initial, { ...initial, shipping: null, postage: null }), {})
})

test("the paid day is sent only for a paid order, and a missing method is not a change", () => {
  assert.deepEqual(fullEditBody({ ...initial, paid: false }, { ...initial, paid: false, paidDay: "2026-10-30" }), {})
  assert.deepEqual(fullEditBody(initial, { ...initial, methodId: null }), {})
})

test("one changed price sends every line, a closed discount as 0 with no reason", () => {
  const form = { ...initial, lines: [line(10, { unitPrice: 950_000 }), line(11, { qty: 1, unitPrice: 500_000, discountReason: "x" })] }
  assert.deepEqual(fullEditBody(initial, form).items, [
    { product_id: 10, quantity: 2, unit_price: 950_000, discount_amount: 0, discount_reason: null },
    { product_id: 11, quantity: 1, unit_price: 500_000, discount_amount: 0, discount_reason: null },
  ])
})

test("a discount goes with its trimmed reason, and a reason alone is not a discount", () => {
  const form = { ...initial, lines: [line(10, { discount: 100_000, discountReason: " مشتری ثابت " }), line(11, { qty: 1, unitPrice: 500_000 })] }
  assert.deepEqual(fullEditBody(initial, form).items?.[0], {
    product_id: 10, quantity: 2, unit_price: 900_000, discount_amount: 100_000, discount_reason: "مشتری ثابت",
  })
  const noAmount = { ...initial, lines: [line(10, { discountReason: "فقط دلیل" }), initial.lines[1]] }
  assert.equal(fullEditBody(initial, noAmount).items?.[0].discount_reason, null)
})

test("the kit: another one sends its id, none sends null, unchanged sends nothing", () => {
  assert.equal(fullEditBody(initial, { ...initial, kitId: 7 }).packaging_kit_id, 7)
  const none = fullEditBody(initial, { ...initial, kitId: null })
  assert.equal("packaging_kit_id" in none, true)
  assert.equal(none.packaging_kit_id, null)
  assert.equal("packaging_kit_id" in fullEditBody(initial, { ...initial }), false)
})

test("a hand fee goes only with a change that recomputes the fee", () => {
  assert.deepEqual(fullEditBody(initial, { ...initial, manualFee: 50_000 }), {})
  assert.equal(fullEditBody(initial, { ...initial, manualFee: 50_000, shipping: 0 }).transaction_fee, 50_000)
  assert.equal(fullEditBody(initial, { ...initial, manualFee: 50_000, methodId: 1 }).transaction_fee, 50_000)
  assert.equal(fullEditBody(initial, { ...initial, manualFee: 50_000, lines: [line(10, { unitPrice: 1 }), initial.lines[1]] }).transaction_fee, 50_000)
  // Postage and text do not recompute the fee: a hand fee would be refused with them.
  assert.equal("transaction_fee" in fullEditBody(initial, { ...initial, manualFee: 50_000, postage: 1 }), false)
})

test("refusals are read from code and details", () => {
  const e = (code, details = {}) => editRefusal({ status: 409, code, details })
  assert.deepEqual(e("ORDER_ALREADY_VOIDED"), { kind: "voided" })
  assert.deepEqual(e("ORDER_EDIT_NOT_ALLOWED", { status: "DRAFT", fields: ["postage_cost"] }), { kind: "notAllowed", status: "DRAFT" })
  assert.deepEqual(e("ORDER_NOT_PAID"), { kind: "notPaid" })
  assert.deepEqual(e("ORDER_ALREADY_SETTLED", { settlement_id: 7 }), { kind: "settled", settlementId: 7 })
  assert.deepEqual(e("PERIOD_CLOSED", { period_end: "2026-10-15", date: "2026-10-05" }), {
    kind: "closed", periodEnd: "2026-10-15", date: "2026-10-05",
  })
  assert.equal(e("PERIOD_CLOSED", {}), null)
  assert.deepEqual(e("MONTH_ALREADY_SETTLED", { jalali_year: 1405, jalali_month: 7 }), { kind: "month", jalaliYear: 1405, jalaliMonth: 7 })
  assert.equal(e("SOMETHING_ELSE"), null)
  assert.equal(editRefusal({ status: 422, code: "ORDER_NOT_PAID", details: {} }), null)
  assert.deepEqual(editBlockerRefusal({ code: "ORDER_ALREADY_SETTLED", details: { order_id: 1, settlement_id: 2 } }), {
    kind: "settled", settlementId: 2,
  })
})

test("a quantity, an added line and a removed line are sent as the whole list", () => {
  const body = fullEditBody(initial, { ...initial, lines: [line(10, { qty: 3 }), line(11, { qty: 1, unitPrice: 500_000 })] })
  assert.deepEqual(body.items?.map((l) => [l.product_id, l.quantity]), [[10, 3], [11, 1]])
  const added = fullEditBody(initial, { ...initial, lines: [...initial.lines, line(12, { qty: 4 })] })
  assert.deepEqual(added.items?.map((l) => l.product_id), [10, 11, 12])
  const removed = fullEditBody(initial, { ...initial, lines: [initial.lines[0]] })
  assert.deepEqual(removed.items?.map((l) => l.product_id), [10])
  assert.equal(fullEditBody(initial, { ...initial, lines: [...initial.lines], manualFee: 5 }).transaction_fee, undefined)
})

test("stored quantities and whether the lines moved (prices and discounts do not move them)", () => {
  const stored = storedQuantities([{ product_id: 10, quantity: 2 }, { product_id: 11, quantity: 1 }])
  assert.deepEqual(stored, { 10: 2, 11: 1 })
  assert.equal(linesMoved([{ productId: 10, qty: 2 }, { productId: 11, qty: 1 }], stored), false)
  assert.equal(linesMoved([{ productId: 10, qty: 3 }, { productId: 11, qty: 1 }], stored), true)
  assert.equal(linesMoved([{ productId: 10, qty: 2 }], stored), true)
  assert.equal(linesMoved([{ productId: 10, qty: 2 }, { productId: 11, qty: 1 }, { productId: null, qty: 1 }], stored), true)
  assert.equal(linesMoved([{ productId: 10, qty: 2 }, { productId: 12, qty: 1 }], stored), true)
})

test("the line refusals are read from their codes, 409 and 422", () => {
  const e = (status, code, details) => ({ status, code, details })
  assert.deepEqual(editRefusal(e(409, "RECIPE_CHANGED_SINCE_SALE", { product_name: "A", changed_at: "2026-11-20 10:00:00" })),
    { kind: "recipeChanged", productName: "A", changedAt: "2026-11-20 10:00:00" })
  assert.deepEqual(editRefusal(e(409, "RECIPE_CHANGED_SINCE_SALE", { product_name: "A", changed_at: null })),
    { kind: "recipeChanged", productName: "A", changedAt: null })
  assert.deepEqual(editRefusal(e(422, "PRODUCT_INACTIVE", { product_name: "B" })), { kind: "inactiveProduct", productName: "B" })
  assert.deepEqual(editRefusal(e(422, "PRODUCT_NO_UNIT_COST", { product_name: "B" })), { kind: "noCost", productName: "B" })
  assert.deepEqual(editRefusal(e(422, "PRODUCT_NO_RECIPE", { product_name: "B" })), { kind: "noRecipe", productName: "B" })
  assert.equal(editRefusal(e(422, "INSUFFICIENT_STOCK", {})), null)
  assert.deepEqual(editBlockerRefusal({ code: "PRODUCT_INACTIVE", details: { product_name: "B" } }), { kind: "inactiveProduct", productName: "B" })
  assert.deepEqual(editBlockerRefusal({ code: "RECIPE_CHANGED_SINCE_SALE", details: { product_name: "A", changed_at: null } }),
    { kind: "recipeChanged", productName: "A", changedAt: null })
})

test("a rejected input is told apart by its code and field", () => {
  const e = (status, code, field, details = {}) => ({ status, code, field, details })
  assert.deepEqual(editInputError(e(422, "DATE_IN_FUTURE", "order_date", { today: "2026-11-28" })), { kind: "futureDate", field: "order_date" })
  assert.deepEqual(editInputError(e(422, "DATE_IN_FUTURE", "paid_date")), { kind: "futureDate", field: "paid_date" })
  assert.deepEqual(editInputError(e(422, "PAYMENT_METHOD_INACTIVE", "payment_method_id")), { kind: "methodInactive" })
  assert.deepEqual(editInputError(e(422, "PAYMENT_METHOD_REQUIRED", "payment_method_id")), { kind: "methodRequired" })
  assert.deepEqual(editInputError(e(422, "PACKAGING_KIT_INACTIVE", "packaging_kit_id")), { kind: "kit" })
  assert.deepEqual(editInputError(e(422, "ORDER_DUPLICATE_ITEM", "items.1.product_id", { index: 1, product_id: 5 })), { kind: "duplicate", line: 2 })
  assert.deepEqual(editInputError(e(422, null, "items.0.discount_amount")), { kind: "line", line: 1, part: "discount_amount" })
  assert.deepEqual(editInputError(e(422, "QUANTITY_NOT_WHOLE", "items.2.quantity")), { kind: "line", line: 3, part: "quantity" })
  assert.deepEqual(editInputError(e(422, null, "items.0.product_id")), { kind: "line", line: 1, part: "product" })
  assert.deepEqual(editInputError(e(422, null, "transaction_fee")), { kind: "feeAmount" })
  assert.deepEqual(editInputError(e(422, null, "notes")), { kind: "other", field: "notes" })
  assert.deepEqual(editInputError(e(404, "NOT_FOUND", null)), { kind: "notFound" })
  assert.equal(editInputError(e(500, null, null)), null)
  assert.equal(editInputError(e(0, null, null)), null)
})
