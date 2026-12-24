// `npm test` — why a preview failed: no connection, a known refusal, or anything else with its code.
import { test } from "node:test"
import assert from "node:assert/strict"
import { classifyPreviewError } from "./preview-error.ts"

test("a backend that was not reached is a connection failure", () => {
  assert.deepEqual(classifyPreviewError({ status: 0, code: null, message: "Backend not reachable" }), { kind: "network" })
})

test("a known refusal keeps the Persian text it carries", () => {
  const error = { status: 409, code: "INSUFFICIENT_STOCK", message: "موجودیِ این قلم کافی نیست." }
  assert.deepEqual(classifyPreviewError(error), { kind: "refusal", message: "موجودیِ این قلم کافی نیست." })
  assert.equal(classifyPreviewError({ status: 422, code: "VALIDATION_FAILED", message: "متن" }).kind, "refusal")
})

test("a server error, an unknown code or a bare HTTP status is unexpected and named", () => {
  assert.deepEqual(classifyPreviewError({ status: 500, code: "APP_ERROR", message: "Internal error" }), { kind: "unexpected", code: "APP_ERROR" })
  assert.deepEqual(classifyPreviewError({ status: 409, code: "SOMETHING_NEW", message: "x" }), { kind: "unexpected", code: "SOMETHING_NEW" })
  assert.deepEqual(classifyPreviewError({ status: 502, code: null, message: "HTTP 502" }), { kind: "unexpected", code: "HTTP_502" })
})

test("something that is not an API error is unexpected", () => {
  for (const value of [null, undefined, new TypeError("boom"), "text"]) {
    assert.deepEqual(classifyPreviewError(value), { kind: "unexpected", code: "UNKNOWN" })
  }
})
