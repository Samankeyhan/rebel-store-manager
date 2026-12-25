/**
 * «ویرایش سفارش»: the edit of an order in place (docs/accounting-rules.md section 20, "Light edit" and "Edit:
 * lines and kit"; PATCH /orders/{id}), lines and quantities included. Which fields the order can take, the body of
 * only the changed fields of the «ثبت فروش» form in edit mode, and how to read a refusal or a rejected input. Dependency-free so `npm test` can run it.
 * Money is integer Rial; days are Gregorian "YYYY-MM-DD" store days (the caller turns the stored moment into a
 * day with lib/jalali.ts `utcToLocal`). The server decides; these rules only keep the form honest.
 */

import { detailNum, detailStr, hasCode, type CodedError, type ErrorCode } from "./error-codes.ts"
import { lineReasonBody, type OrderDiscountRequest } from "./order-discount.ts"

/** The order fields the edit reads (OrderDetailOut.order, only these). */
export type EditableOrder = {
  status: string
  stock_committed: number
  settlement_id: number | null
  payment_method_id: number | null
  payment_reference: string | null
  paid_date: string | null
  shipping_charge: number
  postage_cost: number
  customer_name: string | null
  notes: string | null
}

/** The body of PATCH /orders/{id} and POST /orders/{id}/edit-preview. */
export type EditBody = {
  order_date?: string
  payment_method_id?: number
  payment_reference?: string | null
  paid_date?: string
  shipping_charge?: number
  postage_cost?: number
  customer_name?: string | null
  notes?: string | null
  items?: { product_id: number; quantity: number; unit_price: number; discount_amount: number; discount_reason: string | null; discount_reason_id?: number }[]
  /** null removes it. */
  order_discount?: OrderDiscountRequest | null
  packaging_kit_id?: number | null
  transaction_fee?: number
}

/** One line of the full edit form (the «ثبت فروش» form in edit mode): a closed discount is sent as 0. */
export type FullEditLine = { productId: number; qty: number; unitPrice: number; discount: number; discountReasonId: number | null; discountReason: string }

/** The full edit form, reduced to what PATCH /orders/{id} can change. Days are store days. */
export type FullEditForm = {
  orderDay: string
  /** The order is PAID / COMPLETED: it has a payment day. */
  paid: boolean
  paidDay: string
  methodId: number | null
  /** Integer Rial; null = the field holds no exact amount (saving is blocked). */
  shipping: number | null
  postage: number | null
  kitId: number | null
  lines: FullEditLine[]
  /** The order discount as it would be sent; null = none. */
  orderDiscount: OrderDiscountRequest | null
  /** A fee typed by hand, or null (the server recomputes it when the method, shipping, a price or a discount changes). */
  manualFee: number | null
  reference: string
  customerName: string
  notes: string
}

const lineKey = (l: FullEditLine) => `${l.productId}|${l.qty}|${l.unitPrice}|${l.discount}|${l.discountReasonId ?? ""}|${l.discountReason.trim()}`
const discountKey = (d: OrderDiscountRequest | null | undefined) =>
  d ? [d.amount, d.percent_bps, d.reason_id, d.reason].map((v) => v ?? "").join("|") : ""

/**
 * The PATCH body for the full edit: only what differs from `initial` (the form as the order was loaded). Lines are
 * sent whole (every line) when any price, discount or reason differs; a hand fee goes only with a change that
 * recomputes the fee (method, shipping, lines, order discount), as the server requires. The order discount goes only when the
 * owner changed it: when only the lines did, the server computes a percent again and keeps an amount.
 */
export function fullEditBody(initial: FullEditForm, form: FullEditForm): EditBody {
  const body: EditBody = {}
  if (form.orderDay !== initial.orderDay) body.order_date = form.orderDay
  if (form.methodId != null && form.methodId !== initial.methodId) body.payment_method_id = form.methodId
  if (form.paid && form.paidDay !== initial.paidDay) body.paid_date = form.paidDay
  if (form.shipping != null && form.shipping !== initial.shipping) body.shipping_charge = form.shipping
  if (form.postage != null && form.postage !== initial.postage) body.postage_cost = form.postage
  if (form.kitId !== initial.kitId) body.packaging_kit_id = form.kitId
  const linesChanged =
    form.lines.length !== initial.lines.length || form.lines.some((l, i) => lineKey(l) !== lineKey(initial.lines[i]))
  if (linesChanged) {
    body.items = form.lines.map((l) => ({
      product_id: l.productId,
      quantity: l.qty,
      unit_price: l.unitPrice,
      discount_amount: l.discount,
      ...lineReasonBody(l.discount, { reasonId: l.discountReasonId, reason: l.discountReason }),
    }))
  }
  if (discountKey(form.orderDiscount) !== discountKey(initial.orderDiscount)) body.order_discount = form.orderDiscount
  if (form.manualFee != null && (body.payment_method_id != null || body.shipping_charge != null || body.items || body.order_discount !== undefined)) {
    body.transaction_fee = form.manualFee
  }
  for (const [key, field] of [
    ["payment_reference", "reference"],
    ["customer_name", "customerName"],
    ["notes", "notes"],
  ] as const) {
    if (text(form[field]) !== text(initial[field])) body[key] = text(form[field])
  }
  return body
}

/** The order's stored quantity per product, from its lines (one line per product). */
export function storedQuantities(items: { product_id: number; quantity: number }[]): Record<number, number> {
  const quantities: Record<number, number> = {}
  for (const item of items) quantities[item.product_id] = (quantities[item.product_id] ?? 0) + item.quantity
  return quantities
}

/** The form's lines differ from the stored ones in a product or a quantity (a price or discount alone is not that). */
export function linesMoved(
  lines: { productId: number | null; qty: number }[],
  stored: Record<number, number>
): boolean {
  if (lines.length !== Object.keys(stored).length) return true
  return lines.some((l) => l.productId == null || stored[l.productId] !== l.qty)
}

/** Which fields the order can take now (before the server's closed-day and month checks). */
export type EditLocks = {
  /** Nothing at all: a VOIDED order. */
  none: boolean
  /** order_date, payment method, shipping: a committed PENDING / PAID / COMPLETED order, not settled. */
  money: boolean
  /** postage_cost: as money, but a settled order still takes it. */
  postage: boolean
  /** paid_date: a paid order, not settled. */
  paidDate: boolean
}

const ELIGIBLE = ["PENDING", "PAID", "COMPLETED"]
const PAID = ["PAID", "COMPLETED"]

/** PENDING or PAID and nothing taken from stock yet: the order waits for materials. */
export const isWaiting = (order: { status: string; stock_committed: number }): boolean =>
  (order.status === "PENDING" || order.status === "PAID") && order.stock_committed === 0

export function editLocks(order: Pick<EditableOrder, "status" | "stock_committed" | "settlement_id">): EditLocks {
  if (order.status === "VOIDED") return { none: true, money: false, postage: false, paidDate: false }
  const committed = ELIGIBLE.includes(order.status) && order.stock_committed === 1
  // An order waiting for materials (PENDING / PAID, stock_committed 0, accounting-rules section 25) takes every
  // amount, line and date edit with no stock effect, but not the postage: that is the estimate of the day it is fulfilled.
  const waiting = isWaiting(order)
  const settled = order.settlement_id != null
  return {
    none: false,
    money: (committed || waiting) && !settled,
    postage: committed,
    paidDate: PAID.includes(order.status) && !settled,
  }
}

/** The order may be edited at all (the button shows). */
export const canEdit = (order: { status: string }) => order.status !== "VOIDED"

const text = (s: string): string | null => (s.trim() === "" ? null : s.trim())

/** Why an edit (or its preview blocker) is refused, read from its code and details. */
export type EditRefusal =
  | { kind: "voided" }
  | { kind: "notAllowed"; status: string }
  | { kind: "notPaid" }
  | { kind: "settled"; settlementId: number | null }
  | { kind: "closed"; periodEnd: string; date: string }
  | { kind: "month"; jalaliYear: number | null; jalaliMonth: number | null }
  /** The recipe of a made-to-order line changed after the sale (changedAt null: the sale is older than the log). */
  | { kind: "recipeChanged"; productName: string; changedAt: string | null }
  | { kind: "inactiveProduct"; productName: string }
  | { kind: "noCost"; productName: string }
  | { kind: "noRecipe"; productName: string }

export function editRefusal(e: CodedError): EditRefusal | null {
  if (e.status === 422) {
    const productName = detailStr(e, "product_name") ?? ""
    if (hasCode(e, "PRODUCT_INACTIVE")) return { kind: "inactiveProduct", productName }
    if (hasCode(e, "PRODUCT_NO_UNIT_COST")) return { kind: "noCost", productName }
    if (hasCode(e, "PRODUCT_NO_RECIPE")) return { kind: "noRecipe", productName }
    return null
  }
  if (e.status !== 409) return null
  if (hasCode(e, "RECIPE_CHANGED_SINCE_SALE")) {
    return { kind: "recipeChanged", productName: detailStr(e, "product_name") ?? "", changedAt: detailStr(e, "changed_at") }
  }
  if (hasCode(e, "ORDER_ALREADY_VOIDED")) return { kind: "voided" }
  if (hasCode(e, "ORDER_EDIT_NOT_ALLOWED")) return { kind: "notAllowed", status: detailStr(e, "status") ?? "" }
  if (hasCode(e, "ORDER_NOT_PAID")) return { kind: "notPaid" }
  if (hasCode(e, "ORDER_ALREADY_SETTLED")) return { kind: "settled", settlementId: detailNum(e, "settlement_id") }
  if (hasCode(e, "PERIOD_CLOSED")) {
    const periodEnd = detailStr(e, "period_end")
    if (periodEnd == null) return null
    return { kind: "closed", periodEnd, date: detailStr(e, "date") ?? periodEnd }
  }
  if (hasCode(e, "MONTH_ALREADY_SETTLED")) {
    return { kind: "month", jalaliYear: detailNum(e, "jalali_year"), jalaliMonth: detailNum(e, "jalali_month") }
  }
  return null
}

/** An edit-preview blocker ({code, details}) read like the 409 the edit would answer with. */
export function editBlockerRefusal(blocker: { code: string; details: Record<string, unknown> }): EditRefusal | null {
  // The line refusals of the edit are 422 (a product that cannot take units); every other rule is a 409.
  const status = ["PRODUCT_INACTIVE", "PRODUCT_NO_UNIT_COST", "PRODUCT_NO_RECIPE"].includes(blocker.code) ? 422 : 409
  return editRefusal({ status, code: blocker.code as ErrorCode, details: blocker.details })
}

/**
 * Why the server rejected the INPUT of an edit (the preview or the save answered 422, or 404): read from the code and
 * the field, never from the message. null = not an input error (the network, a server error).
 */
export type EditInputError =
  | { kind: "futureDate"; field: "order_date" | "paid_date" | "other" }
  | { kind: "methodInactive" }
  | { kind: "methodRequired" }
  | { kind: "kit" }
  | { kind: "duplicate"; line: number }
  | { kind: "line"; line: number; part: "quantity" | "unit_price" | "discount_amount" | "product" | "other" }
  | { kind: "feeAmount" }
  /** The order discount is above the lines (or not a valid amount or percent). */
  | { kind: "orderDiscount"; tooLarge: boolean }
  /** A preset reason that is inactive or gone; `line` null = the order discount's. */
  | { kind: "discountReason"; name: string | null; line: number | null }
  | { kind: "notFound" }
  | { kind: "other"; field: string | null }

const LINE_FIELD = /^items\.(\d+)(?:\.(\w+))?$/

export function editInputError(e: CodedError): EditInputError | null {
  if (e.status === 404) return { kind: "notFound" }
  if (e.status !== 422) return null
  if (hasCode(e, "DATE_IN_FUTURE")) {
    return { kind: "futureDate", field: e.field === "order_date" || e.field === "paid_date" ? e.field : "other" }
  }
  if (hasCode(e, "PAYMENT_METHOD_INACTIVE")) return { kind: "methodInactive" }
  if (hasCode(e, "PAYMENT_METHOD_REQUIRED")) return { kind: "methodRequired" }
  if (hasCode(e, "PACKAGING_KIT_INACTIVE", "PACKAGING_KIT_NOT_FOUND")) return { kind: "kit" }
  if (hasCode(e, "ORDER_DUPLICATE_ITEM")) return { kind: "duplicate", line: (detailNum(e, "index") ?? 0) + 1 }
  if (e.field === "transaction_fee") return { kind: "feeAmount" }
  const match = e.field ? LINE_FIELD.exec(e.field) : null
  if (hasCode(e, "ORDER_DISCOUNT_TOO_LARGE")) return { kind: "orderDiscount", tooLarge: true }
  if (hasCode(e, "DISCOUNT_REASON_INACTIVE", "DISCOUNT_REASON_NOT_FOUND")) {
    return { kind: "discountReason", name: detailStr(e, "discount_reason_name"), line: match ? Number(match[1]) + 1 : null }
  }
  if (e.field?.startsWith("order_discount")) return { kind: "orderDiscount", tooLarge: false }
  if (match) {
    const part = match[2] === "product_id" ? "product" : match[2]
    const known = part === "quantity" || part === "unit_price" || part === "discount_amount" || part === "product"
    return { kind: "line", line: Number(match[1]) + 1, part: known ? part : "other" }
  }
  return { kind: "other", field: e.field ?? null }
}

/** The fields shown in the before → after table, in the order the server lists them. */
export const EDIT_FIELDS = [
  "order_date",
  "payment_method_id",
  "transaction_fee",
  "payment_reference",
  "paid_date",
  "shipping_charge",
  "postage_cost",
  "customer_name",
  "notes",
] as const
export type EditField = (typeof EDIT_FIELDS)[number]
export const MONEY_FIELDS: readonly string[] = ["transaction_fee", "shipping_charge", "postage_cost"]
export const DAY_FIELDS: readonly string[] = ["order_date", "paid_date"]
