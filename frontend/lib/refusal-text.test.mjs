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

test("an English message that quotes a Persian name gets the code's Persian text", () => {
  assert.equal(
    refusalMessage("COST_ALREADY_SET", { item_name: "کاغذ" }, "Material 'کاغذ' already has a unit cost"),
    "بهای «کاغذ» قبلاً ثبت شده است. صفحه را تازه کنید.",
  )
  // The name may come first, and may be longer than the English around it.
  assert.equal(
    refusalMessage("MONTH_ALREADY_SETTLED", {}, "درگاه آزمایشی فروشگاه's month 1405/08 is already settled (settlement #3)."),
    "این ماه قبلاً تسویه شده است.",
  )
  assert.equal(
    refusalMessage("CONFLICT", {}, "Material 'کاغذ گلاسهٔ صد و پنجاه گرمی' is not active"),
    REFUSAL_TEXTS.CONFLICT,
  )
  assert.equal(refusalMessage("CONFLICT", {}, "Supplier «چاپخانهٔ نمونه» is not active"), REFUSAL_TEXTS.CONFLICT)
})

test("an English message that quotes a Persian name is kept when the code is unknown or missing", () => {
  const message = "Material 'کاغذ' already has a unit cost"
  assert.equal(refusalMessage("SOMETHING_NEW", {}, message), message)
  assert.equal(refusalMessage("APP_ERROR", {}, message), message)
  assert.equal(refusalMessage(null, null, message), message)
  assert.equal(refusalMessage(undefined, {}, message), message)
})

test("a message the backend already sends in Persian is kept", () => {
  for (const message of [
    "این کار انجام نشد",
    "این روز در دورهٔ بسته‌شدهٔ ۱۴۰۵/۰۷/۰۱ تا ۱۴۰۵/۰۷/۳۰ است؛ ثبت آن سود آن دوره را تغییر می‌دهد",
    "سفارش INV-000012 قبلاً تبدیل شده است.",
    "محصول «Sample Tape» موجود نیست.",
  ]) {
    assert.equal(refusalMessage("CONFLICT", {}, message), message)
  }
})
