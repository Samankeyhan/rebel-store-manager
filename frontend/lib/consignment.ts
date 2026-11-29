/**
 * Consignment («امانی», docs/accounting-rules.md section 24) helpers with no React and no API calls, so `npm test` can run
 * them: the discount percentage as the basis points the API takes, the default price a hand-over line starts at (a
 * PREVIEW that mirrors db/consignments.py `default_unit_price` exactly), and the classification of the backend's
 * consignment refusals by code and details, never by message.
 *
 * Every saved figure (price, cost, owed, paid, out) comes from the API; the checks here only say what is wrong before
 * sending. The backend decides. Amounts are integer Rial.
 */

import { type CodedError, detailNum, detailStr, hasCode } from "./error-codes.ts"

export type PaymentStatus = "UNPAID" | "PARTIAL" | "PAID"

const DIGITS: Record<string, string> = {
  "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4", "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
  "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4", "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
}

/** A discount in basis points as the percentage text a field shows (ASCII digits): 3000 → "30", 1250 → "12.5". */
export function bpsToPercentText(bps: number): string {
  const whole = Math.trunc(bps / 100)
  const frac = bps % 100
  if (frac === 0) return String(whole)
  return `${whole}.${String(frac).padStart(2, "0").replace(/0$/, "")}`
}

/**
 * The basis points a typed percentage means: 0 to 100 with at most two decimals ("۳۰", "12.5", "۱۲٫۵"). Ambiguous text
 * (a comma, a slash) and anything else gives null; nothing is rounded.
 */
export function percentTextToBps(text: string): number | null {
  const ascii = text
    .trim()
    .replace(/[۰-۹٠-٩]/g, (d) => DIGITS[d] ?? d)
    .replace(/٫/g, ".")
  const match = /^(\d{1,3})(?:\.(\d{1,2}))?$/.exec(ascii)
  if (!match) return null
  const bps = Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0") || "0")
  return bps <= 10000 ? bps : null
}

/**
 * The price per item a hand-over line starts at: round_half_even(retail × (10000 − bps) / 10000), exact in BigInt as
 * db/consignments.py `default_unit_price` computes it. A preview: the saved price is the server's. null when it would
 * not be a safe integer.
 */
export function defaultUnitPrice(retail: number, bps: number): number | null {
  if (!Number.isSafeInteger(retail) || retail < 0 || !Number.isInteger(bps) || bps < 0 || bps > 10000) return null
  const one = BigInt(1)
  const two = BigInt(2)
  const base = BigInt(10000)
  const numerator = BigInt(retail) * BigInt(10000 - bps)
  let quotient = numerator / base
  const remainder = numerator % base
  const twice = remainder * two
  if (twice > base || (twice === base && quotient % two === one)) quotient += one
  return quotient <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(quotient) : null
}

/** quantity × price in exact integer Rial; null when it would not be a safe integer. */
export function lineAmount(quantity: number, price: number): number | null {
  const product = BigInt(quantity) * BigInt(price)
  return product <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(product) : null
}

export type ConsignmentErrorKind =
  | { kind: "consignee_inactive" }
  | { kind: "duplicate_item"; index: number | null }
  | { kind: "line_mismatch"; index: number | null }
  | { kind: "exceeds_out"; index: number | null; out: number | null; productName: string | null }
  | { kind: "date_before_handover"; handoverDate: string | null; index: number | null }
  | { kind: "has_activity"; returns: number | null; sales: number | null }
  | { kind: "already_cancelled" }
  | { kind: "stocktake_after"; itemName: string | null; date: string | null }
  | { kind: "order_locked" }
  | { kind: "sale_has_payments"; paid: number | null }
  | { kind: "payment_exceeds_balance"; balance: number | null }
  | { kind: "payment_exceeds_due"; due: number | null }
  | { kind: "payment_allocation_mismatch" }
  | { kind: "payment_order_mismatch" }
  | { kind: "payment_before_sale"; saleDate: string | null }
  | { kind: "period_distributed"; date: string | null }
  | { kind: "date_in_future" }
  | { kind: "amount_too_large" }
  | { kind: "insufficient_stock"; itemName: string | null }
  | { kind: "product_inactive"; productName: string | null }
  | { kind: "product_no_unit_cost"; productName: string | null }
  | { kind: "product_no_recipe"; productName: string | null }
  | { kind: "not_found" }
  | { kind: "other" }

/** Which consignment refusal an API error (or a preview blocker, as {status, code, details}) is. */
export function classifyConsignmentError(e: CodedError): ConsignmentErrorKind {
  if (hasCode(e, "CONSIGNEE_INACTIVE")) return { kind: "consignee_inactive" }
  if (hasCode(e, "CONSIGNMENT_DUPLICATE_ITEM")) return { kind: "duplicate_item", index: detailNum(e, "index") }
  if (hasCode(e, "CONSIGNMENT_LINE_MISMATCH")) return { kind: "line_mismatch", index: detailNum(e, "index") }
  if (hasCode(e, "CONSIGNMENT_QUANTITY_EXCEEDS_OUT"))
    return { kind: "exceeds_out", index: detailNum(e, "index"), out: detailNum(e, "out"), productName: detailStr(e, "product_name") }
  if (hasCode(e, "CONSIGNMENT_DATE_BEFORE_HANDOVER"))
    return { kind: "date_before_handover", handoverDate: detailStr(e, "handover_date"), index: detailNum(e, "index") }
  if (hasCode(e, "CONSIGNMENT_HAS_ACTIVITY")) return { kind: "has_activity", returns: detailNum(e, "returns"), sales: detailNum(e, "sales") }
  if (hasCode(e, "CONSIGNMENT_ALREADY_CANCELLED")) return { kind: "already_cancelled" }
  if (hasCode(e, "STOCKTAKE_AFTER_HANDOVER")) return { kind: "stocktake_after", itemName: detailStr(e, "item_name"), date: detailStr(e, "stocktake_date") }
  if (hasCode(e, "CONSIGNMENT_ORDER_LOCKED")) return { kind: "order_locked" }
  if (hasCode(e, "CONSIGNMENT_SALE_HAS_PAYMENTS")) return { kind: "sale_has_payments", paid: detailNum(e, "paid") }
  if (hasCode(e, "CONSIGNEE_PAYMENT_EXCEEDS_BALANCE")) return { kind: "payment_exceeds_balance", balance: detailNum(e, "balance") }
  if (hasCode(e, "CONSIGNEE_PAYMENT_EXCEEDS_DUE")) return { kind: "payment_exceeds_due", due: detailNum(e, "due") }
  if (hasCode(e, "CONSIGNEE_PAYMENT_ALLOCATION_MISMATCH")) return { kind: "payment_allocation_mismatch" }
  if (hasCode(e, "CONSIGNEE_PAYMENT_ORDER_MISMATCH")) return { kind: "payment_order_mismatch" }
  if (hasCode(e, "CONSIGNEE_PAYMENT_BEFORE_SALE")) return { kind: "payment_before_sale", saleDate: detailStr(e, "sale_date") }
  if (hasCode(e, "PERIOD_ALREADY_DISTRIBUTED")) return { kind: "period_distributed", date: detailStr(e, "date") }
  if (hasCode(e, "DATE_IN_FUTURE")) return { kind: "date_in_future" }
  if (hasCode(e, "AMOUNT_TOO_LARGE")) return { kind: "amount_too_large" }
  if (hasCode(e, "INSUFFICIENT_STOCK")) return { kind: "insufficient_stock", itemName: detailStr(e, "item_name") }
  if (hasCode(e, "PRODUCT_INACTIVE")) return { kind: "product_inactive", productName: detailStr(e, "product_name") }
  if (hasCode(e, "PRODUCT_NO_UNIT_COST")) return { kind: "product_no_unit_cost", productName: detailStr(e, "product_name") }
  if (hasCode(e, "PRODUCT_NO_RECIPE")) return { kind: "product_no_recipe", productName: detailStr(e, "product_name") }
  if (e.status === 404) return { kind: "not_found" }
  return { kind: "other" }
}

/** A preview blocker ({code, details}, as the previews list them) as the error it stands for. */
export function blockerAsError(blocker: { code: string; details: Record<string, unknown> }): CodedError {
  return { status: 409, code: blocker.code as CodedError["code"], details: blocker.details }
}

/** The units of a line still to place when the typed quantities are applied: never below 0, null when `typed` is not a count. */
export function clampQuantity(typed: number, out: number): number {
  if (!Number.isFinite(typed) || typed < 0) return 0
  return Math.min(Math.trunc(typed), out)
}
