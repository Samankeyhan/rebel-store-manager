import { test } from "node:test"
import assert from "node:assert/strict"
import { ERROR_CODES } from "./error-codes.ts"
import { REFUSAL_TEXTS, refusalMessage } from "./refusal-text.ts"

const persian = /[؀-ۿ]/
const latin = /[A-Za-z]/

test("every known refusal has a Persian text with no English in it, with and without details", () => {
  for (const code of Object.keys(ERROR_CODES)) {
    if (code === "APP_ERROR") continue
    const text = refusalMessage(code, {}, "Some English message from the backend")
    assert.match(text, persian, code)
    assert.doesNotMatch(text, latin, code)
    assert.doesNotMatch(text, /undefined|null/, code)
  }
})

test("there is a text for every code but the catch-all, and for nothing else", () => {
  assert.deepEqual(Object.keys(REFUSAL_TEXTS).sort(), Object.keys(ERROR_CODES).filter((c) => c !== "APP_ERROR").sort())
})

test("a name the refusal carries is in the text", () => {
  assert.equal(refusalMessage("INSUFFICIENT_STOCK", { item_name: "جعبه" }, "Not enough"), "موجودیِ «جعبه» کافی نیست.")
  assert.equal(refusalMessage("INSUFFICIENT_STOCK", {}, "Not enough"), "موجودیِ این قلم کافی نیست.")
  assert.match(refusalMessage("STOCKTAKE_AFTER_SALE", { item_name: "کاغذ" }, "A count"), /«کاغذ»/)
  assert.match(refusalMessage("PRODUCT_INACTIVE", { product_name: "کاست" }, "archived"), /«کاست»/)
})

test("the catch-all, an unknown code and no code keep the message", () => {
  assert.equal(refusalMessage("APP_ERROR", {}, "Internal error"), "Internal error")
  assert.equal(refusalMessage("SOMETHING_NEW", {}, "what"), "what")
  assert.equal(refusalMessage(null, null, "Backend not reachable"), "Backend not reachable")
  assert.equal(refusalMessage("toString", {}, "x"), "x")
})

test("a message the backend already sends in Persian is kept", () => {
  assert.equal(refusalMessage("CONFLICT", {}, "این کار انجام نشد"), "این کار انجام نشد")
})
