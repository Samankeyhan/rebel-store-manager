/**
 * The order discount («تخفیف کل فاکتور», docs/accounting-rules.md section 7) and the reason of a discount, as the sale
 * form holds them. Dependency-free (no React, no API) so `npm test` can run it. Money is integer Rial; a percent is
 * basis points (1000 = 10%). The amount here is a PREVIEW that mirrors db/order_discount.py `amount_of`; what is saved
 * is the server's, and so is the split over the lines (never computed here).
 */

import { bpsToPercentText, percentTextToBps } from "./consignment.ts"
import { toLatinDigits, toPersianDigits } from "./persian-numbers.ts"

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

/** A preset's default (DiscountReasonOut.default_discount): exactly one of the two is set. */
export type DefaultDiscount = { amount: number | null; percent_bps: number | null }

/** Basis points as the text a percent field holds: Persian digits, «٫» for the decimal mark. */
export const percentTextOf = (bps: number): string => toPersianDigits(bpsToPercentText(bps)).replace(".", "٫")

/** A typed percent, lowered to 100 when it is more; anything that is not a number stays as typed (`percentInvalid`). */
export function capPercentText(text: string): { text: string; capped: boolean } {
  const latin = toLatinDigits(text.trim()).replace(/٫/g, ".")
  const capped = /^\d+(\.\d*)?$/.test(latin) && Number(latin) > 100
  return capped ? { text: percentTextOf(10000), capped } : { text, capped }
}

/** An amount no higher than `max`. With nothing to discount yet (`max` 0, no item picked) a default is kept whole. */
const capDefault = (amount: number, max: number) => (max > 0 ? Math.min(amount, max) : amount)

/** What picking a reason fills in the order discount: its default's type and value; nothing without a default. */
export function orderDefaultFill(d: DefaultDiscount | null | undefined, itemsNet: number): Partial<OrderDiscountForm> {
  if (d?.percent_bps != null) return { mode: "percent", percentText: percentTextOf(d.percent_bps) }
  if (d?.amount != null) return { mode: "amount", amount: capDefault(d.amount, itemsNet) }
  return {}
}

/** The same for a line discount, which is always an amount: a percent default fills nothing. */
export const lineDefaultFill = (d: DefaultDiscount | null | undefined, gross: number): { discount?: number } =>
  d?.amount != null ? { discount: capDefault(d.amount, gross) } : {}

/** A preset's default as Settings edits it. `amount` null = the typed amount is not exact. */
export type DefaultForm = { mode: "none" | "amount" | "percent"; amount: number | null; percentText: string }

export const defaultForm = (d: DefaultDiscount | null | undefined): DefaultForm => ({
  mode: d?.percent_bps != null ? "percent" : d?.amount != null ? "amount" : "none",
  amount: d?.amount ?? 0,
  percentText: d?.percent_bps != null ? percentTextOf(d.percent_bps) : "",
})

/** The `default_discount` of a body: null = no default; undefined = a type without a valid value above 0. */
export function defaultRequest(form: DefaultForm): { amount: number } | { percent_bps: number } | null | undefined {
  if (form.mode === "none") return null
  if (form.mode === "amount") return form.amount ? { amount: form.amount } : undefined
  const bps = percentTextToBps(form.percentText)
  return bps ? { percent_bps: bps } : undefined
}

/** Whether a body's default is the stored one. */
export const sameDefault = (a: ReturnType<typeof defaultRequest>, stored: DefaultDiscount | null): boolean =>
  JSON.stringify(a) === JSON.stringify(defaultRequest(defaultForm(stored)))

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
    percentText: percent ? percentTextOf(stored.percent_bps as number) : "",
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
