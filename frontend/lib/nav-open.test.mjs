// `npm test` — which groups of the menu are open, and a browser that stores nothing.
import { test } from "node:test"
import assert from "node:assert/strict"
import { groupIsOpen, readOpenGroups, saveOpenGroups, toggleGroup } from "./nav-open.ts"

const IDS = ["sales", "stock", "money"]
const store = (text = null) => ({ getItem: () => text, setItem: (_key, value) => void (text = value) })
const START = { open: [], closedHere: false }

test("the current page's group is open by itself, the others are closed", () => {
  assert.deepEqual(IDS.map((id) => groupIsOpen(START, id, "stock")), [false, true, false])
  assert.deepEqual(IDS.map((id) => groupIsOpen(START, id, undefined)), [false, false, false]) // the dashboard
})

test("opening and closing another group, several at once", () => {
  const one = toggleGroup(START, "sales", "stock")
  const two = toggleGroup(one, "money", "stock")
  assert.deepEqual(two, { open: ["sales", "money"], closedHere: false })
  assert.deepEqual(toggleGroup(two, "sales", "stock").open, ["money"])
  assert.deepEqual(START, { open: [], closedHere: false })
})

test("the current group can be closed; on the next page it opens again", () => {
  const closed = toggleGroup({ open: ["stock"], closedHere: false }, "stock", "stock")
  assert.equal(groupIsOpen(closed, "stock", "stock"), false)
  assert.deepEqual(closed.open, []) // closed by hand: not open elsewhere either
  assert.equal(groupIsOpen({ ...closed, closedHere: false }, "stock", "stock"), true)
  assert.equal(groupIsOpen(toggleGroup(closed, "stock", "stock"), "stock", "stock"), true)
})

test("opening another group leaves the closed current one closed", () => {
  const closed = toggleGroup(START, "stock", "stock")
  assert.equal(groupIsOpen(toggleGroup(closed, "sales", "stock"), "stock", "stock"), false)
})

test("a group that opened by itself is not remembered", () => {
  assert.equal(groupIsOpen(START, "stock", "sales"), false)
})

test("what is saved is read back, without groups that are gone", () => {
  const s = store()
  saveOpenGroups(["money", "old", "sales"], s)
  assert.deepEqual(readOpenGroups(IDS, s), ["sales", "money"])
})

test("nothing stored, or something unreadable: all closed", () => {
  for (const text of [null, "", "{", "null", "5", '"sales"', '{"sales":true}', "[1,null]"]) assert.deepEqual(readOpenGroups(IDS, store(text)), [], text)
})

test("a storage that fails, or none at all, never throws", () => {
  const broken = { getItem() { throw new Error("blocked") }, setItem() { throw new Error("full") } }
  assert.deepEqual(readOpenGroups(IDS, broken), [])
  assert.doesNotThrow(() => saveOpenGroups(["sales"], broken))
  assert.deepEqual(readOpenGroups(IDS, null), [])
  assert.doesNotThrow(() => saveOpenGroups(["sales"], null))
})

test("a browser where even reading localStorage throws", () => {
  const before = Object.getOwnPropertyDescriptor(globalThis, "localStorage")
  Object.defineProperty(globalThis, "localStorage", { configurable: true, get() { throw new Error("SecurityError") } })
  try {
    assert.deepEqual(readOpenGroups(IDS), [])
    assert.doesNotThrow(() => saveOpenGroups(["sales"]))
  } finally {
    if (before) Object.defineProperty(globalThis, "localStorage", before)
    else delete globalThis.localStorage
  }
})
