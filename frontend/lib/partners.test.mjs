import assert from "node:assert/strict"
import test from "node:test"

import { advanceWarningText, refusalText } from "../components/partners/copy.ts"
import {
  advanceWarning,
  bpText,
  classifyPartnerError,
  isNameTaken,
  lastEndedMonthEnd,
  parsePercent,
  setInForce,
  settlementOf,
  shareMonthOptions,
  splitState,
  totalBp,
} from "./partners.ts"

test("parsePercent: basis points, Persian digits, at most 2 decimals, 0 to 100", () => {
  assert.deepEqual(parsePercent("۳۳٫۳۳"), { bp: 3333, error: null })
  assert.deepEqual(parsePercent("35"), { bp: 3500, error: null })
  assert.deepEqual(parsePercent("0"), { bp: 0, error: null })
  assert.equal(parsePercent("").error, "empty")
  assert.equal(parsePercent("-5").error, "format")
  assert.equal(parsePercent("1.234").error, "decimals")
  assert.equal(parsePercent("100.01").error, "range")
  assert.equal(bpText(3333), "۳۳٫۳۳")
})

test("the split is ok only at exactly 100", () => {
  assert.equal(splitState(totalBp([3333, 3333, 3334])), "ok")
  assert.equal(splitState(totalBp([3333, 3333, 3333])), "under")
  assert.equal(splitState(totalBp([5000, 5001])), "over")
  assert.equal(splitState(totalBp([5000, null])), "invalid")
})

test("names clash ignoring case and spaces", () => {
  assert.equal(isNameTaken("  ali ", [{ name: "Ali" }]), true)
  assert.equal(isNameTaken("", [{ name: "Ali" }]), false)
})

test("the advance warning: new, deeper, or none", () => {
  const p = (balance_before, advance_after, makes) => ({ balance_before, advance_after, makes_or_deepens_advance: makes })
  assert.equal(advanceWarning(p(1000, 0, 0)), null)
  assert.deepEqual(advanceWarning(p(1000, 500, 1)), { kind: "new", advance: 500 })
  assert.deepEqual(advanceWarning(p(-500, 900, 1)), { kind: "deeper", from: 500, to: 900 })
  assert.match(advanceWarningText({ kind: "new", advance: 250_000_000 }), /پیش‌برداشت خواهید داشت/)
})

test("«تسویه» brings the balance to zero", () => {
  assert.deepEqual(settlementOf(700), { kind: "WITHDRAWAL", amount: 700 })
  assert.deepEqual(settlementOf(-700), { kind: "DEPOSIT", amount: 700 })
  assert.equal(settlementOf(0), null)
})

test("lastEndedMonthEnd is the day before the current Jalali month", () => {
  assert.equal(lastEndedMonthEnd("2026-12-08"), "2026-11-21") // 30 Aban 1405
  assert.equal(lastEndedMonthEnd("2026-03-21"), "2026-03-20") // 29 Esfand 1404
})

test("share months run from the current one, over the year's end", () => {
  const months = shareMonthOptions(1405, 9, true)
  assert.equal(months.length, 12)
  assert.deepEqual([months[0], months[4]], [{ year: 1405, month: 9 }, { year: 1406, month: 1 }])
  assert.deepEqual(shareMonthOptions(1405, 9, false)[0], { year: 1405, month: 1 })
})

test("setInForce: the latest set starting on or before the month, else the first", () => {
  const sets = [
    { jalali_year: 1405, jalali_month: 3, id: 1 },
    { jalali_year: 1405, jalali_month: 9, id: 2 },
  ]
  assert.equal(setInForce(sets, { year: 1405, month: 1 }).id, 1)
  assert.equal(setInForce(sets, { year: 1405, month: 8 }).id, 1)
  assert.equal(setInForce(sets, { year: 1406, month: 1 }).id, 2)
  assert.equal(setInForce([], { year: 1405, month: 1 }), null)
})

test("backend refusals are read by code and have Persian text", () => {
  const e = (code, details = {}) => ({ status: 409, code, details })
  assert.deepEqual(classifyPartnerError(e("SHARE_SUM", { total_basis_points: 9999 })), { kind: "shareSum", total: 9999 })
  assert.deepEqual(classifyPartnerError(e("CLOSING_NOT_AFTER_LAST", { period_end: "2026-10-22" })), {
    kind: "closingNotAfterLast",
    periodEnd: "2026-10-22",
  })
  assert.equal(classifyPartnerError(e("SOMETHING_ELSE")), null)
  for (const code of ["SHARE_MONTH_PAST", "PARTNER_HAS_SHARE", "PARTNER_MOVEMENT_FROM_PAYOUT", "CLOSING_NOT_LATEST"])
    assert.doesNotMatch(refusalText(classifyPartnerError(e(code))), /[A-Za-z]/)
})
