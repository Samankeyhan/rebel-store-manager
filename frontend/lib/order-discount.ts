/**
 * The order discount («تخفیف کل فاکتور», docs/accounting-rules.md section 7) and the reason of a discount, as the sale
 * form holds them. Dependency-free (no React, no API) so `npm test` can run it. Money is integer Rial; a percent is
 * basis points (1000 = 10%). The amount here is a PREVIEW that mirrors db/order_discount.py `amount_of`; what is saved
 * is the server's, and so is the split over the lines (never computed here).
 */

import { bpsToPercentText, percentTextToBps } from "./consignment.ts"
import { toPersianDigits } from "./persian-numbers.ts"

/** A discount's reason: a preset (`reasonId`), else a typed text ("" = no reason). */
export type ReasonChoice = { reasonId: number | null; reason: string }

export type OrderDiscountForm = ReasonChoice & {
  open: boolean
  /** An amount unless the owner switches to a percent; each keeps what was typed in it. */
  mode: "amount" | "percent"
  amount: number
  percentText: string
}

export type OrderDiscountRequest = { amount?: number; percent_bps?: number; reason_id?: number; reason?: string }

/** OrderDiscountOut: the stored discount of an order. */
export type StoredOrderDiscount = { amount: number; percent_bps: number | null; reason_id: number | null; reason: string | null }

export const NO_ORDER_DISCOUNT: OrderDiscountForm = {
  open: false,
  mode: "amount",
  amount: 0,
  percentText: "",
  reasonId: null,
  reason: "",
}

/** A stored reason as a choice: the preset, else the typed text. */
export const reasonChoice = (id: number | null | undefined, text: string | null): ReasonChoice =>
  id != null ? { reasonId: id, reason: "" } : { reasonId: null, reason: text ?? "" }

/** The form of an order's stored discount: a percent stays a percent. */
export function orderDiscountForm(stored: StoredOrderDiscount | null | undefined): OrderDiscountForm {
  if (!stored) return NO_ORDER_DISCOUNT
  const percent = stored.percent_bps != null
  return {
    open: true,
    mode: percent ? "percent" : "amount",
    amount: percent ? 0 : stored.amount,
    percentText: percent ? toPersianDigits(bpsToPercentText(stored.percent_bps as number)).replace(".", "٫") : "",
    ...reasonChoice(stored.reason_id, stored.reason),
  }
}

/** The typed percent in basis points; an empty field is 0 (no discount); null = not a percent from 0 to 100. */
function bpsOf(form: OrderDiscountForm): number | null {
  return form.percentText.trim() === "" ? 0 : percentTextToBps(form.percentText)
}

/** The percent field holds text that is not a percent: the order cannot be submitted. */
export const percentInvalid = (form: OrderDiscountForm): boolean =>
  form.open && form.mode === "percent" && bpsOf(form) === null

/** round_half_even(base × bps / 10000), exact in BigInt. */
export function percentOf(base: number, bps: number): number {
  const one = BigInt(1)
  const two = BigInt(2)
  const whole = BigInt(10000)
  const product = BigInt(Math.max(base, 0)) * BigInt(bps)
  const quotient = product / whole
  const twice = (product % whole) * two
  return Number(twice > whole || (twice === whole && quotient % two === one) ? quotient + one : quotient)
}

/** What the discount takes off items of `itemsNet` (the lines after their own discounts, no shipping). */
export function orderDiscountAmount(form: OrderDiscountForm, itemsNet: number): number {
  if (!form.open) return 0
  return form.mode === "amount" ? form.amount : percentOf(itemsNet, bpsOf(form) ?? 0)
}

/** The `order_discount` of a body: null = none (closed, or nothing typed). */
export function orderDiscountRequest(form: OrderDiscountForm): OrderDiscountRequest | null {
  if (!form.open) return null
  const size = form.mode === "amount" ? { amount: form.amount } : { percent_bps: bpsOf(form) ?? 0 }
  if (!Object.values(size)[0]) return null
  const text = form.reason.trim()
  return { ...size, ...(form.reasonId != null ? { reason_id: form.reasonId } : text ? { reason: text } : {}) }
}

/** The reason fields of a line of a body; a line with no discount has no reason. */
export function lineReasonBody(discount: number, choice: ReasonChoice): { discount_reason: string | null; discount_reason_id?: number } {
  if (discount <= 0) return { discount_reason: null }
  if (choice.reasonId != null) return { discount_reason: null, discount_reason_id: choice.reasonId }
  return { discount_reason: choice.reason.trim() || null }
}
