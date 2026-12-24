// `npm test` — the orders list's page size: what the URL may ask for and how many pages that gives.
import { test } from "node:test"
import assert from "node:assert/strict"
import { DEFAULT_PAGE_SIZE, PAGE_SIZES, pageCountFor, readPageSize } from "./page-size.ts"

test("the offered sizes are read as written", () => {
  for (const size of PAGE_SIZES) assert.equal(readPageSize(String(size)), size)
})

test("a missing or unknown size is the default", () => {
  assert.equal(DEFAULT_PAGE_SIZE, 25)
  for (const value of [null, "", "0", "-25", "13", "1000", "25.0", "abc"]) assert.equal(readPageSize(value), 25)
})

test("the page count follows the size and is never below 1", () => {
  assert.equal(pageCountFor(0, 25), 1)
  assert.equal(pageCountFor(25, 25), 1)
  assert.equal(pageCountFor(26, 25), 2)
  assert.equal(pageCountFor(101, 12), 9)
})
