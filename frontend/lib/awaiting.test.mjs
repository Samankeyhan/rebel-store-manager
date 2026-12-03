// `npm test` — orders waiting for materials: the sale form's stock check and body, the waiting page's selection,
// how a refused fulfilment is read, and the warning when a sale takes stock that waiting orders need.
import { test } from "node:test"
import assert from "node:assert/strict"
import {
  FULFIL_MAX,
  blockerAsError,
  checkKey,
  checkableLines,
  fulfilBody,
  fulfilRefusal,
  keepListed,
  planFulfil,
  preselect,
  saleNeeds,
  stockCheckBody,
  toggle,
  waitingBody,
  waitingOverlap,
  waitingStatus,
} from "./awaiting.ts"

const row = (id, fifo = 1, problem = null) => ({ id, invoice_number: `INV-${id}`, fifo_fulfillable: fifo, problem })

test("checkableLines: every line needs a product and a whole quantity of at least 1, else nothing is checked", () => {
  assert.equal(checkableLines([]), null)
  assert.equal(checkableLines([{ productId: null, qty: 1 }]), null)
  assert.equal(checkableLines([{ productId: 4, qty: 0 }]), null)
  assert.equal(checkableLines([{ productId: 4, qty: 1.5 }]), null)
  assert.deepEqual(checkableLines([{ productId: 4, qty: 2 }, { productId: 5, qty: 1 }]), [
    { product_id: 4, quantity: 2 },
    { product_id: 5, quantity: 1 },
  ])
})

test("the stock check body and its key follow the lines, the channel and the kit choice", () => {
  const lines = [{ productId: 4, qty: 3 }]
  assert.deepEqual(stockCheckBody("WEBSITE", lines, { kind: "default" }), {
    channel: "WEBSITE", items: [{ product_id: 4, quantity: 3 }], packaging_kit_id: "default",
  })
  assert.equal(stockCheckBody("WEBSITE", lines, { kind: "none" }).packaging_kit_id, null)
  assert.equal(stockCheckBody("WEBSITE", lines, { kind: "kit", id: 9 }).packaging_kit_id, 9)
  assert.equal(stockCheckBody("WEBSITE", [], { kind: "none" }), null)
  const key = checkKey("WEBSITE", lines, { kind: "default" })
  assert.equal(key, checkKey("WEBSITE", [{ productId: 4, qty: 3 }], { kind: "default" }))
  assert.notEqual(key, checkKey("WEBSITE", [{ productId: 4, qty: 4 }], { kind: "default" }))
  assert.notEqual(key, checkKey("INSTAGRAM", lines, { kind: "default" }))
  assert.notEqual(key, checkKey("WEBSITE", lines, { kind: "kit", id: 2 }))
  assert.equal(checkKey("WEBSITE", [{ productId: null, qty: 1 }], { kind: "none" }), null)
})

test("waitingStatus: PENDING and PAID stay, COMPLETED waits as PAID, a draft cannot wait", () => {
  assert.equal(waitingStatus("PENDING"), "PENDING")
  assert.equal(waitingStatus("PAID"), "PAID")
  assert.equal(waitingStatus("COMPLETED"), "PAID")
  assert.equal(waitingStatus("DRAFT"), null)
})

test("waitingBody sets the waiting status, drops the postage and flags the order; a draft throws", () => {
  const body = { channel: "WEBSITE", status: "COMPLETED", postage_cost: 500, paid_date: "2026-12-01", items: [] }
  assert.deepEqual(waitingBody(body), {
    channel: "WEBSITE", status: "PAID", postage_cost: null, paid_date: "2026-12-01", items: [], awaiting_materials: true,
  })
  assert.equal(waitingBody({ status: "PENDING" }).status, "PENDING")
  assert.throws(() => waitingBody({ status: "DRAFT" }))
  assert.equal(body.status, "COMPLETED") // the form's body is not mutated
})

test("preselect ticks the orders the oldest-first suggestion marked; toggle and keepListed never mutate", () => {
  const rows = [row(1, 1), row(2, 0), row(3, 1), row(4, 0, "PRODUCT_NO_UNIT_COST")]
  const picked = preselect(rows)
  assert.deepEqual([...picked].sort(), [1, 3])
  assert.deepEqual([...toggle(picked, 2)].sort(), [1, 2, 3])
  assert.deepEqual([...toggle(picked, 1)], [3])
  assert.deepEqual([...picked].sort(), [1, 3])
  assert.deepEqual([...keepListed(new Set([1, 3, 99]), rows)].sort(), [1, 3])
})

test("planFulfil: chosen in list order; a problem blocks, an unsuggested order only warns, more than 200 blocks", () => {
  const rows = [row(1, 1), row(2, 0), row(3, 0, "PRODUCT_NO_RECIPE")]
  const empty = planFulfil(rows, new Set())
  assert.equal(empty.canRun, false)
  const fit = planFulfil(rows, new Set([1]))
  assert.deepEqual(fit.chosen.map((r) => r.id), [1])
  assert.equal(fit.canRun, true)
  const maybe = planFulfil(rows, new Set([2, 1]))
  assert.deepEqual(maybe.chosen.map((r) => r.id), [1, 2])
  assert.deepEqual(maybe.unsuggested.map((r) => r.id), [2])
  assert.equal(maybe.canRun, true)
  const bad = planFulfil(rows, new Set([1, 3]))
  assert.deepEqual(bad.withProblem.map((r) => r.id), [3])
  assert.equal(bad.canRun, false)
  const many = Array.from({ length: FULFIL_MAX + 1 }, (_, i) => row(i + 1))
  const all = planFulfil(many, new Set(many.map((r) => r.id)))
  assert.equal(all.tooMany, true)
  assert.equal(all.canRun, false)
})

test("fulfilBody lists the chosen ids and adds the day only when one is picked", () => {
  assert.deepEqual(fulfilBody([{ id: 3 }, { id: 5 }], null), { order_ids: [3, 5] })
  assert.deepEqual(fulfilBody([{ id: 3 }], "2026-12-01"), { order_ids: [3], fulfil_date: "2026-12-01" })
})

test("fulfilRefusal reads the code and details, never the message", () => {
  const short = fulfilRefusal({
    status: 409,
    code: "FULFIL_STOCK_SHORT",
    details: { orders: [{ order_id: 7, invoice_number: "INV-7", shortages: [{ item_name: "قاب سی دی", unit: "عدد", missing: 2 }] }] },
  })
  assert.deepEqual(short, { kind: "short", orders: [{ orderId: 7, invoice: "INV-7", shortages: [{ name: "قاب سی دی", unit: "عدد", missing: 2 }] }] })
  assert.deepEqual(fulfilRefusal({ status: 409, code: "ORDER_NOT_AWAITING", details: { order_id: 4 } }), { kind: "notAwaiting", orderId: 4 })
  assert.deepEqual(fulfilRefusal({ status: 409, code: "ORDER_ALREADY_VOIDED", details: {} }), { kind: "voided" })
  assert.deepEqual(fulfilRefusal({ status: 422, code: "DATE_IN_FUTURE", details: { today: "2026-12-03" } }), { kind: "future" })
  assert.deepEqual(
    fulfilRefusal({ status: 422, code: "FULFIL_DATE_BEFORE_ORDER", details: { order_id: 2, order_day: "2026-11-20" } }),
    { kind: "beforeOrder", orderId: 2, orderDay: "2026-11-20" }
  )
  assert.deepEqual(fulfilRefusal({ status: 409, code: "PERIOD_ALREADY_DISTRIBUTED", details: { period_end: "2026-11-30" } }), { kind: "closed", periodEnd: "2026-11-30" })
  assert.deepEqual(fulfilRefusal({ status: 422, code: "PRODUCT_NO_UNIT_COST", details: { product_name: "A" } }), { kind: "noCost", productName: "A" })
  assert.deepEqual(fulfilRefusal({ status: 422, code: "PRODUCT_NO_RECIPE", details: { product_name: "B" } }), { kind: "noRecipe", productName: "B" })
  assert.deepEqual(fulfilRefusal({ status: 500, code: null }), { kind: "other" })
  assert.deepEqual(fulfilRefusal(blockerAsError({ code: "ORDER_NOT_AWAITING", details: { order_id: 9 } })), { kind: "notAwaiting", orderId: 9 })
})

const recipes = {
  10: [
    { material_id: 1, quantity_needed: 1, cost_basis: "PER_UNIT", material_type: "STOCK" },
    { material_id: 2, quantity_needed: 0.5, cost_basis: "PER_BATCH", material_type: "STOCK" },
    { material_id: 3, quantity_needed: 1, cost_basis: "PER_UNIT", material_type: "SERVICE" },
  ],
}

test("saleNeeds: finished units first, the rest from the recipe (PER_BATCH once, services skipped), and the kit once", () => {
  const needs = saleNeeds(
    [
      { id: 10, stock: 2, madeToOrder: true, qty: 5 },
      { id: 20, stock: 9, madeToOrder: false, qty: 3 },
    ],
    recipes,
    [{ material_id: 1, quantity: 1 }, { material_id: 4, quantity: 1 }]
  )
  assert.deepEqual(Object.fromEntries(needs), { "PRODUCT:10": 2, "MATERIAL:1": 3 + 1, "MATERIAL:2": 0.5, "PRODUCT:20": 3, "MATERIAL:4": 1 })
  // a made-to-order line fully covered by finished stock needs no material
  assert.deepEqual(Object.fromEntries(saleNeeds([{ id: 10, stock: 9, madeToOrder: true, qty: 4 }], recipes, [])), { "PRODUCT:10": 4 })
  // two lines of one product add up before the finished stock is split
  assert.equal(saleNeeds([{ id: 10, stock: 1, madeToOrder: true, qty: 2 }, { id: 10, stock: 1, madeToOrder: true, qty: 2 }], recipes, []).get("MATERIAL:1"), 3)
})

test("waitingOverlap names the items a sale takes that waiting orders also need and the sale leaves short for them", () => {
  const waiting = [
    { item_type: "MATERIAL", item_id: 1, item_name: "قاب سی دی", unit: "عدد", needed: 4, in_stock: 10 },
    { item_type: "MATERIAL", item_id: 2, item_name: "سی دی خام", unit: "عدد", needed: 4, in_stock: 100 },
    { item_type: "PRODUCT", item_id: 20, item_name: "کاست", unit: "piece", needed: 2, in_stock: 3 },
  ]
  const needs = new Map([["MATERIAL:1", 8], ["MATERIAL:2", 8], ["PRODUCT:20", 1], ["MATERIAL:9", 5]])
  // the disc has 100 for 8 + 4; the cassette keeps exactly the 2 that wait (3 − 1): only the CD case is named
  assert.deepEqual(waitingOverlap(needs, waiting), [{ name: "قاب سی دی", unit: "عدد", waitingNeeds: 4, afterSale: 2 }])
  // exactly enough is no warning; an item the sale does not take is never named
  assert.deepEqual(waitingOverlap(new Map([["PRODUCT:20", 1]]), waiting), [])
  assert.deepEqual(waitingOverlap(new Map(), waiting), [])
  assert.deepEqual(waitingOverlap(new Map([["PRODUCT:20", 2]]), waiting), [{ name: "کاست", unit: "piece", waitingNeeds: 2, afterSale: 1 }])
})
