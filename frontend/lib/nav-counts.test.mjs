// `npm test` — the numbers of the menu: on the item, on its closed group, and nothing at 0 or after an error.
import { test } from "node:test"
import assert from "node:assert/strict"
import { NAV_ITEMS, NAV_MENU } from "./nav.ts"
import { countsOf, getNavCounts, setNavCount, subscribeNavCounts } from "./nav-counts.ts"

const group = (id) => NAV_MENU.find((e) => e.id === id).items
const waiting = NAV_ITEMS.filter((i) => i.href === "/orders/awaiting")

test("the waiting orders are counted on «در انتظار متریال» and on «فروش», nowhere else", () => {
  assert.deepEqual(countsOf(waiting, { awaiting: 3 }), [{ counter: "awaiting", count: 3 }])
  assert.deepEqual(countsOf(group("sales"), { awaiting: 3 }), [{ counter: "awaiting", count: 3 }])
  for (const id of ["stock", "buying", "money", "admin"]) assert.deepEqual(countsOf(group(id), { awaiting: 3 }), [])
})

test("Sazito's orders that wait show on «سفارش‌ها», and beside the other number on «فروش»", () => {
  const orders = NAV_ITEMS.filter((i) => i.href === "/orders")
  assert.deepEqual(countsOf(orders, { awaiting: 3, sazito: 2 }), [{ counter: "sazito", count: 2 }])
  assert.deepEqual(countsOf(group("sales"), { awaiting: 3, sazito: 2 }), [
    { counter: "sazito", count: 2 },
    { counter: "awaiting", count: 3 },
  ])
})

test("0 and unknown show nothing", () => {
  assert.deepEqual(countsOf(waiting, { awaiting: 0 }), [])
  assert.deepEqual(countsOf(waiting, {}), [])
})

test("a new number reaches the menu once; an error takes the old one away", () => {
  let calls = 0
  const stop = subscribeNavCounts(() => calls++)
  setNavCount("awaiting", 4)
  setNavCount("awaiting", 4)
  assert.equal(calls, 1)
  assert.equal(getNavCounts().awaiting, 4)
  setNavCount("awaiting", null)
  setNavCount("awaiting", null)
  assert.equal(calls, 2)
  assert.deepEqual(getNavCounts(), {})
  stop()
  setNavCount("awaiting", 1)
  assert.equal(calls, 2)
  setNavCount("awaiting", null)
})
