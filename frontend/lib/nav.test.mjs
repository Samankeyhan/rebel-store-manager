// `npm test` — the side menu: one list, every screen once, the group of a page, and what a role sees.
import { test } from "node:test"
import assert from "node:assert/strict"
import { existsSync, readFileSync } from "node:fs"
import { NAV_ITEMS, NAV_MENU, findNavGroup, findNavItem, isGroup, menuFor, screenNeeds, screenTitle } from "./nav.ts"
import { can } from "./session.ts"

const shape = (menu) => menu.map((e) => (isGroup(e) ? [e.title, ...e.items.map((i) => i.href)] : e.href))
const role = (...permissions) => (needs) => can(needs, { status: "ready", me: { permissions } })
const MANAGER = role("read", "write", "manage_users")
const VIEWER = role("read")

test("the menu is the owner's: two items at the top, then five groups in this order", () => {
  assert.deepEqual(shape(NAV_MENU), [
    "/",
    "/sales/new",
    ["فروش", "/orders", "/orders/awaiting", "/consignment", "/postage"],
    ["انبار و تولید", "/products", "/production", "/packaging", "/adjustments", "/stocktake"],
    ["خرید و هزینه", "/purchases", "/suppliers", "/expenses"],
    ["مالی", "/settlements", "/cash-position", "/loans", "/partners", "/reports"],
    ["مدیریت", "/users", "/settings"],
  ])
})

test("every item is there once, with its own page; group ids are unique", () => {
  assert.equal(NAV_ITEMS.length, 21)
  assert.equal(new Set(NAV_ITEMS.map((i) => i.href)).size, 21)
  assert.equal(new Set(NAV_ITEMS.map((i) => i.title)).size, 21)
  for (const { href } of NAV_ITEMS) assert.ok(existsSync(new URL(`../app${href === "/" ? "" : href}/page.tsx`, import.meta.url)), href)
  const ids = NAV_MENU.filter(isGroup).map((g) => g.id)
  assert.equal(new Set(ids).size, ids.length)
})

test("check-writes still reads the items that need a permission: each on one line of nav.ts", () => {
  const source = readFileSync(new URL("./nav.ts", import.meta.url), "utf8")
  const read = [...source.matchAll(/href: "([^"]+)"[^}\n]*needs: "\w+"/g)].map((m) => m[1])
  for (const item of NAV_ITEMS.filter((i) => i.needs)) assert.ok(read.includes(item.href), item.href)
})

test("the group of a page, also for the pages below an item", () => {
  const group = (path) => findNavGroup(path)?.title
  assert.equal(group("/orders/"), "فروش")
  assert.equal(group("/orders/view/"), "فروش")
  assert.equal(group("/orders/awaiting/"), "فروش")
  assert.equal(group("/consignment/handover/"), "فروش")
  assert.equal(group("/loans/view/"), "مالی")
  assert.equal(group("/users/"), "مدیریت")
  // The items at the top and the pages outside the menu have none.
  for (const path of ["/", "/sales/new/", "/account/", "/nowhere/"]) assert.equal(group(path), undefined)
})

test("the current item: the waiting page is not «سفارش‌ها»", () => {
  assert.equal(findNavItem("/orders/awaiting/").href, "/orders/awaiting")
  assert.equal(findNavItem("/orders/view/").href, "/orders")
  assert.equal(findNavItem("/").href, "/")
})

test("titles and permissions are found inside the groups", () => {
  assert.equal(screenTitle("/stocktake/"), "شمارش موجودی")
  assert.equal(screenTitle("/account/"), "حساب من")
  assert.equal(screenNeeds("/stocktake/"), "write")
  assert.equal(screenNeeds("/users/"), "manage_users")
  assert.equal(screenNeeds("/orders/"), undefined)
})

test("«مدیر» sees all of it", () => assert.deepEqual(shape(menuFor(MANAGER)), shape(NAV_MENU)))

test("«بازدیدکننده» sees the same groups without what he cannot use", () => {
  assert.deepEqual(shape(menuFor(VIEWER)), [
    "/",
    ["فروش", "/orders", "/orders/awaiting", "/consignment", "/postage"],
    ["انبار و تولید", "/products", "/production", "/packaging", "/adjustments"],
    ["خرید و هزینه", "/purchases", "/suppliers", "/expenses"],
    ["مالی", "/settlements", "/cash-position", "/loans", "/partners", "/reports"],
    ["مدیریت", "/settings"],
  ])
  assert.deepEqual(shape(menuFor(MANAGER)), shape(NAV_MENU)) // the list itself was not changed
})

test("a group with nothing left is not shown", () => {
  const admin = NAV_MENU.find((e) => e.id === "admin")
  const settings = admin.items.find((i) => i.href === "/settings")
  settings.needs = "manage_users"
  try {
    assert.ok(!menuFor(VIEWER).some((e) => e.id === "admin"))
  } finally {
    delete settings.needs
  }
})
