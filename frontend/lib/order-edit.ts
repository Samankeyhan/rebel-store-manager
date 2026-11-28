/**
 * «ویرایش سفارش»: the edit of an order in place (docs/accounting-rules.md section 20, "Light edit" and "Edit:
 * lines and kit"; PATCH /orders/{id}). Which fields the order can take, the body of only the changed fields of
 * the «ثبت فروش» form in edit mode, and how to read a refusal. Dependency-free so `npm test` can run it.
 * Money is integer Rial; days are Gregorian "YYYY-MM-DD" store days (the caller turns the stored moment into a
 * day with lib/jalali.ts `utcToLocal`). The server decides; these rules only keep the form honest.
 */

import { detailNum, detailStr, hasCode, type CodedError, type ErrorCode } from "./error-codes.ts"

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
  items?: { product_id: number; quantity: number; unit_price: number; discount_amount: number; discount_reason: string | null }[]
  packaging_kit_id?: number | null
  transaction_fee?: number
}

/** One line of the full edit form (the «ثبت فروش» form in edit mode): a closed discount is sent as 0. */
export type FullEditLine = { productId: number; qty: number; unitPrice: number; discount: number; discountReason: string }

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
  /** A fee typed by hand, or null (the server recomputes it when the method, shipping or a price changes). */
  manualFee: number | null
  reference: string
  customerName: string
  notes: string
}

const lineKey = (l: FullEditLine) => `${l.productId}|${l.qty}|${l.unitPrice}|${l.discount}|${l.discountReason.trim()}`

/**
 * The PATCH body for the full edit: only what differs from `initial` (the form as the order was loaded). Lines are
 * sent whole (every line) when any price, discount or reason differs; a hand fee goes only with a change that
 * recomputes the fee (method, shipping, lines), as the server requires.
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
      discount_reason: l.discount > 0 && l.discountReason.trim() ? l.discountReason.trim() : null,
    }))
  }
  if (form.manualFee != null && (body.payment_method_id != null || body.shipping_charge != null || body.items)) {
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

export function editLocks(order: Pick<EditableOrder, "status" | "stock_committed" | "settlement_id">): EditLocks {
  if (order.status === "VOIDED") return { none: true, money: false, postage: false, paidDate: false }
  const committed = ELIGIBLE.includes(order.status) && order.stock_committed === 1
  const settled = order.settlement_id != null
  return {
    none: false,
    money: committed && !settled,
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

export function editRefusal(e: CodedError): EditRefusal | null {
  if (e.status !== 409) return null
  if (hasCode(e, "ORDER_ALREADY_VOIDED")) return { kind: "voided" }
  if (hasCode(e, "ORDER_EDIT_NOT_ALLOWED")) return { kind: "notAllowed", status: detailStr(e, "status") ?? "" }
  if (hasCode(e, "ORDER_NOT_PAID")) return { kind: "notPaid" }
  if (hasCode(e, "ORDER_ALREADY_SETTLED")) return { kind: "settled", settlementId: detailNum(e, "settlement_id") }
  if (hasCode(e, "PERIOD_ALREADY_DISTRIBUTED")) {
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
  return editRefusal({ status: 409, code: blocker.code as ErrorCode, details: blocker.details })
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
