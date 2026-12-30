// `npm test` — Sazito's orders: when the confirm button opens, what it sends, and what changed after the decision.
import { test } from "node:test"
import assert from "node:assert/strict"
import { shiftDays } from "./jalali.ts"
import {
  NO_CHOICE, byNeed, cardsMoving, changeRows, confirmBody, decideOnce, firstChoice, httpStatus, isStale, otherName, preselected, readTime, readiness, stillThere, wasCancelled,
} from "./sazito.ts"

const block = (code) => ({ code, kind: "BLOCK" })
const accept = (code) => ({ code, kind: "ACCEPT" })
const choose = (code) => ({ code, kind: "CHOOSE" })
const line = (variant_id, quantity, price = 100, title = `p${variant_id}`) => ({ variant_id, title, quantity, price, raw_price: price })

test("an order with nothing wrong waits only for the packaging; «بدون بسته‌بندی» is an answer", () => {
  assert.deepEqual(readiness([], NO_CHOICE), { blocks: [], open: ["KIT"], ready: false })
  assert.equal(readiness([], { ...NO_CHOICE, kit: 3 }).ready, true)
  assert.equal(readiness([], { ...NO_CHOICE, kit: null }).ready, true)
})

test("no choice on the card opens what must be solved elsewhere", () => {
  const all = { kit: 1, methodId: 1, reasonId: 1, saleReasonId: 1, accepted: ["PRODUCT_UNMAPPED", "NOT_PAID"] }
  assert.deepEqual(readiness([block("PRODUCT_UNMAPPED"), block("NOT_PAID")], all), {
    blocks: ["PRODUCT_UNMAPPED", "NOT_PAID"],
    open: [],
    ready: false,
  })
})

test("each question is answered by its own choice", () => {
  const issues = [accept("PAID_DIFFERENT"), accept("MAYBE_TYPED"), choose("PAYMENT_METHOD"), choose("DISCOUNT_REASON")]
  assert.deepEqual(readiness(issues, { ...NO_CHOICE, kit: 1 }).open, ["PAID_DIFFERENT", "MAYBE_TYPED", "PAYMENT_METHOD", "DISCOUNT_REASON"])
  assert.deepEqual(readiness(issues, { kit: 1, methodId: 5, reasonId: null, accepted: ["MAYBE_TYPED"] }).open, ["PAID_DIFFERENT", "DISCOUNT_REASON"])
  assert.equal(readiness(issues, { kit: 1, methodId: 5, reasonId: 2, accepted: ["MAYBE_TYPED", "PAID_DIFFERENT"] }).ready, true)
})

test("a sale price waits for its own reason: nothing is filled in, and the reason of the order's discount is no answer", () => {
  const issues = [choose("DISCOUNT_REASON"), choose("SALE_REASON")]
  const opened = firstChoice(3, [3])
  assert.equal(opened.saleReasonId, null)
  assert.deepEqual(readiness(issues, { ...opened, reasonId: 2 }).open, ["SALE_REASON"])
  const chosen = { ...opened, reasonId: 2, saleReasonId: 4 }
  assert.equal(readiness(issues, chosen).ready, true)
  assert.equal(confirmBody("f", issues, chosen, false).sale_reason_id, 4)
  assert.equal(stillThere(chosen, [3], [], [2]).saleReasonId, null) // archived meanwhile: asked again
})

test("the body holds only what was chosen, and only the ticks the order asks for", () => {
  assert.equal(confirmBody("f", [], NO_CHOICE, false), null)
  assert.deepEqual(confirmBody("f", [accept("MAYBE_TYPED")], { kit: null, methodId: null, reasonId: 2, saleReasonId: null, accepted: ["MAYBE_TYPED", "GONE"] }, true), {
    fingerprint: "f",
    packaging_kit_id: null,
    payment_method_id: null,
    order_discount_reason_id: 2,
    sale_reason_id: null,
    accept: ["MAYBE_TYPED"],
    awaiting_materials: true,
  })
})

test("before and after: cancelled or paid first, then products, amounts and texts", () => {
  const rows = changeRows([
    { field: "city", before: "A", after: null },
    { field: "codes", before: [], after: ["x", "y"] },
    { field: "total", before: 500, after: 700 },
    { field: "is_paid", before: 1, after: 0 },
    { field: "lines", before: [line(1, 1), line(2, 1), line(4, 1)], after: [line(1, 3), line(3, 1), line(4, 1)] },
  ])
  assert.deepEqual(
    rows.map((r) => (r.kind === "line" ? [r.title, r.before?.quantity ?? null, r.after?.quantity ?? null] : [r.field, r.before, r.after])),
    [["is_paid", true, false], ["p1", 1, 3], ["p2", 1, null], ["p3", null, 1], ["total", 500, 700], ["city", "A", null], ["codes", null, "x، y"]]
  )
})

test("a new price of the same quantity is a change; two lines of one product stay two", () => {
  const priced = changeRows([{ field: "lines", before: [line(1, 1, 100)], after: [line(1, 1, 80)] }])
  assert.equal(priced.length, 1)
  assert.equal(priced[0].price, true)
  assert.deepEqual(changeRows([{ field: "lines", before: [line(1, 1), line(1, 2, 90)], after: [line(1, 1)] }]).map((r) => r.after), [null])
})

test("a cancellation is told apart", () => {
  assert.equal(wasCancelled([{ field: "is_cancelled", before: 0, after: 1 }]), true)
  assert.equal(wasCancelled([{ field: "is_cancelled", before: 1, after: 0 }]), false)
  assert.equal(wasCancelled([{ field: "total", before: 0, after: 1 }]), false)
})

test("products without a choice come first, with the suggestion already picked", () => {
  const row = (variant_id, product_id, suggested_product_id) => ({ variant_id, title: "", product_id, suggested_product_id })
  const rows = [row(1, 7, null), row(2, null, 9), row(3, null, null)]
  assert.deepEqual(byNeed(rows).map((r) => r.variant_id), [2, 3, 1])
  assert.deepEqual(rows.map(preselected), [7, 9, null])
})

test("a card opens with the suggested packaging, unless that kit is gone", () => {
  assert.equal(firstChoice(3, [2, 3]).kit, 3)
  assert.equal(firstChoice(3, [2]).kit, undefined)
  assert.equal(firstChoice(null, [2]).kit, undefined)
  assert.equal(readiness([], firstChoice(3, [3])).ready, true)
})

test("the time of the start is read in either digits", () => {
  assert.deepEqual(["9:05", "۰۹:۰۵", " 23:59 ", "24:00", "12:60", "12", ""].map(readTime), ["09:05", "09:05", "23:59", null, null, null, null])
})

test("days around a day cross months and years", () => {
  assert.deepEqual([shiftDays("2026-12-20", 30), shiftDays("2027-01-10", -30), shiftDays("2026-03-22", 0)], ["2027-01-19", "2026-12-11", "2026-03-22"])
})

test("what was archived after it was chosen counts as not chosen", () => {
  const choice = { kit: 3, methodId: 1, reasonId: 2, saleReasonId: 2, accepted: ["MAYBE_TYPED"] }
  assert.deepEqual(stillThere(choice, [3], [1], [2]), choice)
  assert.deepEqual(stillThere(choice, [4], [5], []), { kit: undefined, methodId: null, reasonId: null, saleReasonId: null, accepted: ["MAYBE_TYPED"] })
  assert.equal(stillThere({ ...choice, kit: null }, [], [], []).kit, null) // «بدون بسته‌بندی» cannot be archived
})

test("only a card that is old is read again; every other refusal stays on it", () => {
  for (const code of ["SAZITO_ORDER_CHANGED", "SAZITO_ORDER_WRONG_STATE", "SAZITO_ORDER_BLOCKED"]) assert.equal(isStale(code), true)
  for (const code of ["MONTH_ALREADY_SETTLED", "INSUFFICIENT_STOCK", "SAZITO_LINK_REFUSED", null, undefined]) assert.equal(isStale(code), false)
})

test("a failed read gives its number, never its code", () => {
  assert.equal(httpStatus("HTTP_503"), 503)
  assert.equal(httpStatus("KEY_REFUSED"), null)
})

test("the buttons stay locked after a decision was made, and open again after a refusal", async () => {
  const locks = []
  await decideOnce((on) => locks.push(on), async () => locks.push("recorded"), () => locks.push("refused"))
  assert.deepEqual(locks, [true, "recorded"])
  locks.length = 0
  await decideOnce((on) => locks.push(on), () => Promise.reject(new Error("short")), async (e) => locks.push(e.message))
  assert.deepEqual(locks, [true, "short", false]) // unlocked only after the refusal was dealt with
})

test("an item whose product has another name shows Sazito's name; spaces and signs are no difference", () => {
  assert.equal(otherName("Album 21 (Adele)", "Album Bad (Michael Jackson)"), "Album 21 (Adele)")
  assert.equal(otherName("سی‌دی آلبوم 21 از Adele", "سی دی آلبوم 21 – از adele"), null)
  assert.equal(otherName("Album 21", null), null) // no product yet: the card says that instead
})

test("a card that slides under the pointer takes no click, until the cards stand still", () => {
  let now = 1000
  const cards = cardsMoving(() => now)
  cards.redrawn() // the page was only looked at again: nothing is held back
  assert.equal(cards.moving(), false)
  cards.decided()
  now += 1500 // a slow connection: the list is not there yet
  assert.equal(cards.moving(), true)
  cards.redrawn()
  now += 600
  assert.equal(cards.moving(), true)
  now += 100
  assert.equal(cards.moving(), false)
  cards.decided()
  now += 3000 // the list never came: the page is not blocked for good
  assert.equal(cards.moving(), false)
})
