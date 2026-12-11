/**
 * Partner helpers with no React and no API calls, so `npm test` can run them:
 * percentage text ↔ basis points, the exact 100 check, the advance warning,
 * the «تسویه» pre-fill, default days/months and the classification of the
 * backend's refusals.
 *
 * Balances, earnings and the split of profit are never computed here: db/
 * does that (accounting-rules section 11).
 */

import { type CodedError, detailNum, detailStr, hasCode } from "./error-codes.ts"
import { dateToISO, isoToDate, jalaliMonthRange, toJalali } from "./jalali.ts"
import { formatQuantity, toLatinDigits, toPersianDigits } from "./persian-numbers.ts"

/** 100% in basis points; one basis point is a hundredth of a percent. */
export const HUNDRED_PERCENT = 10000

export type PercentError = "empty" | "format" | "decimals" | "range"
export type ParsedPercent = { bp: number; error: null } | { bp: null; error: PercentError }

/**
 * A typed percentage → whole basis points: Persian, Arabic-Indic or Latin
 * digits, "." / "٫" / "/" as the decimal mark, at most 2 decimals, 0 ≤ p ≤ 100.
 * 0 means the partner is left out of the set.
 */
export function parsePercent(text: string): ParsedPercent {
  const s = toLatinDigits(text.trim()).replace(/[٫/]/g, ".")
  if (s === "") return { bp: null, error: "empty" }
  const m = /^(\d*)(?:\.(\d*))?$/.exec(s)
  if (!m || (m[1] === "" && !m[2])) return { bp: null, error: "format" }
  const frac = m[2] ?? ""
  if (frac.length > 2) return { bp: null, error: "decimals" }
  const whole = m[1] === "" ? 0 : Number(m[1])
  const bp = whole * 100 + Number(frac.padEnd(2, "0"))
  if (!Number.isSafeInteger(bp) || bp > HUNDRED_PERCENT) return { bp: null, error: "range" }
  return { bp, error: null }
}

/** 3333 → "۳۳٫۳۳". */
export function bpText(bp: number): string {
  const pct = bp / 100
  const s = String(pct)
  return /e/i.test(s) ? formatQuantity(pct) : toPersianDigits(s.replace(".", "٫"))
}

/** Σ of basis points; null while any row is invalid. */
export function totalBp(values: readonly (number | null)[]): number | null {
  let total = 0
  for (const v of values) {
    if (v === null) return null
    total += v
  }
  return total
}

/** "ok" only at exactly 100.00. */
export function splitState(total: number | null): "ok" | "under" | "over" | "invalid" {
  if (total === null) return "invalid"
  return total === HUNDRED_PERCENT ? "ok" : total < HUNDRED_PERCENT ? "under" : "over"
}

/** A new partner's name is taken when it matches any partner, active or not, ignoring case and outer spaces. */
export function isNameTaken(name: string, partners: readonly { name: string }[]): boolean {
  const key = name.trim().toLowerCase()
  return key !== "" && partners.some((p) => p.name.trim().toLowerCase() === key)
}

export type AdvanceWarning = { kind: "new"; advance: number } | { kind: "deeper"; from: number; to: number } | null

/** What the movement form warns about (it never blocks): a new advance, or a deeper one. */
export function advanceWarning(p: {
  balance_before: number
  advance_after: number
  makes_or_deepens_advance: number
}): AdvanceWarning {
  if (!p.makes_or_deepens_advance) return null
  return p.balance_before >= 0
    ? { kind: "new", advance: p.advance_after }
    : { kind: "deeper", from: -p.balance_before, to: p.advance_after }
}

/** «تسویه»: the movement that brings a balance to 0 (withdraw what is owed, or deposit the advance). */
export function settlementOf(balance: number): { kind: "WITHDRAWAL" | "DEPOSIT"; amount: number } | null {
  if (balance > 0) return { kind: "WITHDRAWAL", amount: balance }
  return balance < 0 ? { kind: "DEPOSIT", amount: -balance } : null
}

/** The last day of the Jalali month before the one containing `today`. */
export function lastEndedMonthEnd(today: string): string {
  const d = isoToDate(jalaliMonthRange(isoToDate(today)).from)
  d.setDate(d.getDate() - 1)
  return dateToISO(d)
}

export type MonthKey = { year: number; month: number }

/**
 * The start months offered for a share change: the current Jalali month and
 * the 11 after it; with no share set yet, also the months of this year before it.
 */
export function shareMonthOptions(year: number, month: number, hasSets: boolean): MonthKey[] {
  const out: MonthKey[] = []
  const first = hasSets ? month : 1
  for (let m = first; m < month + 12; m++)
    out.push(m <= 12 ? { year, month: m } : { year: year + 1, month: m - 12 })
  return out
}

/** The lines in force for a month: the latest set that starts on or before it, else the first set. */
export function setInForce<T extends { jalali_year: number; jalali_month: number }>(
  sets: readonly T[],
  at: MonthKey
): T | null {
  let found: T | null = sets[0] ?? null
  for (const s of sets)
    if (s.jalali_year < at.year || (s.jalali_year === at.year && s.jalali_month <= at.month)) found = s
  return found
}

/** The Jalali year and month of a Gregorian day. */
export function monthOf(iso: string): MonthKey {
  const j = toJalali(iso)
  return { year: j.year, month: j.month }
}

export type PartnerRefusal =
  | { kind: "shareSum"; total: number | null }
  | { kind: "monthPast" }
  | { kind: "setNotDeletable" }
  | { kind: "hasShare" }
  | { kind: "fromPayout" }
  | { kind: "closingNotAfterLast"; periodEnd: string | null }
  | { kind: "closingNotLatest" }
  | { kind: "closingReopened" }
  | { kind: "dateFuture" }

/** The backend's partner and closing refusals by code; null = show its message. */
export function classifyPartnerError(e: CodedError): PartnerRefusal | null {
  if (hasCode(e, "SHARE_SUM")) return { kind: "shareSum", total: detailNum(e, "total_basis_points") }
  if (hasCode(e, "SHARE_MONTH_PAST")) return { kind: "monthPast" }
  if (hasCode(e, "SHARE_SET_NOT_DELETABLE")) return { kind: "setNotDeletable" }
  if (hasCode(e, "PARTNER_HAS_SHARE")) return { kind: "hasShare" }
  if (hasCode(e, "PARTNER_MOVEMENT_FROM_PAYOUT")) return { kind: "fromPayout" }
  if (hasCode(e, "CLOSING_NOT_AFTER_LAST")) return { kind: "closingNotAfterLast", periodEnd: detailStr(e, "period_end") }
  if (hasCode(e, "CLOSING_NOT_LATEST")) return { kind: "closingNotLatest" }
  if (hasCode(e, "CLOSING_ALREADY_REOPENED")) return { kind: "closingReopened" }
  if (hasCode(e, "DATE_IN_FUTURE")) return { kind: "dateFuture" }
  return null
}
