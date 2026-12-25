/**
 * Form state for the record-sale screen: one reducer, plus the mapping from
 * that state to the POST /orders body (api/schemas/orders.py OrderCreate).
 */

import type { Catalog, OrderCreate, OrderDetail, PaymentMethod, Schemas } from "@/lib/api"
import type { CorrectionPrefill } from "@/lib/order-correction"
import type { EditLocks, FullEditForm } from "@/lib/order-edit"
// A relative path with its extension: `npm test` runs this file in Node, which has no "@/" alias.
import { NO_ORDER_DISCOUNT, lineReasonBody, orderDiscountAmount, orderDiscountRequest, percentInvalid, type OrderDiscountForm } from "../../lib/order-discount.ts"
import type { Channel, SaleStatus } from "./copy"

export type Product = Schemas["ProductOut"]
export type Kit = Schemas["KitDetailOut"]

export type Line = {
  key: number
  productId: number | null
  qty: number
  unitPrice: number
  /** A typed price survives channel changes. */
  priceEdited: boolean
  discountOpen: boolean
  discount: number
  /** A preset reason; null = the typed `discountReason` ("" = none). */
  discountReasonId: number | null
  discountReason: string
}

/** "default" = let the channel decide; "none" = «بدون بسته‌بندی». */
export type KitChoice = { kind: "default" } | { kind: "none" } | { kind: "kit"; id: number }

/** "default" = the channel's default payment method; "none" = «بدون روش». */
export type PaymentChoice = { kind: "default" } | { kind: "none" } | { kind: "method"; id: number }

/**
 * The payment method the order will use, resolved from the choice, the
 * channel default and the methods list (see resolveMethod). Only "none" and
 * "method" can be submitted; the others block saving with a message.
 */
export type ResolvedMethod =
  | { kind: "none" }
  | { kind: "method"; method: PaymentMethod }
  /** The method (chosen or the channel default) is inactive: the API would refuse it. */
  | { kind: "inactive"; method: PaymentMethod; isDefault: boolean }
  /** The methods couldn't be loaded (or the id isn't listed) but the order needs one: retry, never send null. */
  | { kind: "unavailable"; id: number }

const PAID = ["PAID", "COMPLETED"]

/** What POST /orders rejected, classified so the UI can place it. */
export type ServerIssue =
  | {
      kind: "stock"
      itemName: string
      needed: number
      available: number
      /** Set when item_name is one of this order's products. */
      productId: number | null
      /** Material unit, when item_name is a material. */
      unit: string | null
    }
  | { kind: "noCost"; productId: number; name: string }
  | { kind: "noRecipe"; productId: number; name: string }
  | { kind: "generic"; message: string; code: string }
  /** A payment error the screen places next to its field (closed month, future paid date, inactive method…). */
  | { kind: "payment"; field: "paid_date" | "payment_method_id" | "transaction_fee"; message: string }
  /** The sale day itself was refused (DATE_IN_FUTURE on order_date); shown under «تاریخ فروش». */
  | { kind: "orderDate"; message: string }

/**
 * A money field whose typed text gives no exact Rial amount (MoneyInput
 * reported null and shows why: two Toman decimals, a Rial decimal, a minus
 * sign, too large). Its last exact value stays in the
 * form; the field id is listed here, and while any is, nothing is submitted.
 */
export type MoneyField = `price:${number}` | `discount:${number}` | "orderDiscount" | "shipping" | "fee" | "postage"

export const priceField = (key: number): MoneyField => `price:${key}`
export const discountField = (key: number): MoneyField => `discount:${key}`

export type FormState = {
  channel: Channel
  customerName: string
  lines: Line[]
  /** «تخفیف کل فاکتور». */
  orderDiscount: OrderDiscountForm
  /** null = the channel's default shipping charge. 0 is a real override. */
  shipping: number | null
  kit: KitChoice
  payment: PaymentChoice
  /**
   * "auto": a payment method is resolved and the backend computes the fee
   * (transaction_fee: null). "manual": the owner typed the fee (`fee`).
   * Without a method the typed `fee` is always sent, as before.
   */
  feeMode: "auto" | "manual"
  /** The typed fee: a manual override, or the fee of an order with no method. */
  fee: number
  /** Receipt / tracking number (optional). */
  reference: string
  /**
   * The sale day (Gregorian "YYYY-MM-DD", store day). null = today, and the
   * body then omits order_date. A past day backdates the sale; paid_date
   * follows it unless a payment day was picked.
   */
  orderDate: string | null
  /** The picked payment day; null = the order's own day (what the server stores by default). */
  paidDate: string | null
  invalidMoney: MoneyField[]
  status: SaleStatus
  saving: boolean
  serverIssue: ServerIssue | null
  result: OrderDetail | null
  /**
   * Edit mode («ویرایش سفارش», PATCH /orders/{id}): the order edited in place, else null. Its channel and status
   * stay; lines, quantities, postage and notes change on the form.
   */
  editOf: number | null
  /** Edit mode: the order's postage cost (integer Rial; the frozen figure, not an estimate). */
  postage: number | null
  /** Edit mode: the order's notes. */
  notes: string
  /** Edit mode: which fields the order can take (lib/order-edit.ts editLocks); null for a sale or a correction. */
  editLocks: EditLocks | null
  /** Edit mode: the order's own status (DRAFT, PENDING, PAID, COMPLETED, CANCELLED, REFUNDED); null otherwise. */
  editStatus: string | null
}

/** Edit mode: a group of fields the order cannot take (its status, a settlement). `money` = date, method, shipping, lines, kit. */
export const fieldLocked = (state: FormState, group: "money" | "postage" | "paidDate"): boolean =>
  state.editLocks != null && !state.editLocks[group]

export function emptyLine(key: number): Line {
  return {
    key,
    productId: null,
    qty: 1,
    unitPrice: 0,
    priceEdited: false,
    discountOpen: false,
    discount: 0,
    discountReasonId: null,
    discountReason: "",
  }
}

export function initialState(firstLineKey: number): FormState {
  return {
    channel: "WEBSITE",
    customerName: "",
    lines: [emptyLine(firstLineKey)],
    orderDiscount: NO_ORDER_DISCOUNT,
    shipping: null,
    kit: { kind: "default" },
    payment: { kind: "default" },
    feeMode: "auto",
    fee: 0,
    reference: "",
    orderDate: null,
    paidDate: null,
    invalidMoney: [],
    status: "COMPLETED",
    saving: false,
    serverIssue: null,
    result: null,
    editOf: null,
    postage: null,
    notes: "",
    editLocks: null,
    editStatus: null,
  }
}

/**
 * The form for «ویرایش سفارش»: every field of the order (`order-correction.ts` correctionPrefill, which reads an order into form values), plus its postage and notes.
 * Nothing is sent until the owner changes something (lib/order-edit.ts fullEditBody compares with this state).
 * The sale day stays explicit (never "today"), so a midnight between opening and saving is not a change.
 */
export function editState(
  prefill: CorrectionPrefill,
  order: { id: number; status: string; postage_cost: number; notes: string | null },
  /** What the order can take now (lib/order-edit.ts editLocks, read by the caller). */
  locks: EditLocks,
  nextKey: () => number
): FormState {
  const known: SaleStatus[] = ["DRAFT", "PENDING", "PAID", "COMPLETED"]
  const status = (known as string[]).includes(order.status) ? (order.status as SaleStatus) : "PENDING"
  return {
    ...initialState(nextKey()),
    channel: prefill.channel as Channel,
    customerName: prefill.customerName,
    lines: prefill.lines.map((l) => ({
      key: nextKey(),
      productId: l.productId,
      qty: l.qty,
      unitPrice: l.unitPrice,
      priceEdited: true,
      discountOpen: l.discount > 0,
      discount: l.discount,
      discountReasonId: l.discountReasonId,
      discountReason: l.discountReason,
    })),
    orderDiscount: prefill.orderDiscount,
    shipping: prefill.shipping,
    kit: prefill.kit,
    payment: prefill.payment,
    reference: prefill.reference,
    paidDate: prefill.paidDate,
    editOf: order.id,
    orderDate: prefill.orderDate,
    status,
    postage: order.postage_cost,
    notes: order.notes ?? "",
    editLocks: locks,
    editStatus: order.status,
  }
}

/** The channel's default shipping charge (0 when the channel doesn't charge shipping). */
export function defaultShipping(state: FormState, catalog: Catalog): number {
  const ch = catalog.settings.channels[state.channel]
  return ch?.applies_shipping_charge ? catalog.settings.default_shipping_charge : 0
}

/** The lines after their own discounts: what the order discount is taken from. */
export const itemsNetOf = (state: FormState): number =>
  state.lines.reduce((sum, l) => sum + l.qty * l.unitPrice - (l.discountOpen ? l.discount : 0), 0)

/**
 * The order's customer total — items after their discounts and the order discount + shipping (the backend's
 * customer_total, section 7 revenue). The fee preview is asked for exactly
 * this amount, and the summary's total is the same figure.
 */
export function orderTotal(state: FormState, catalog: Catalog): number {
  const itemsNet = itemsNetOf(state)
  return itemsNet - orderDiscountAmount(state.orderDiscount, itemsNet) + (state.shipping ?? defaultShipping(state, catalog))
}

/** WHOLESALE sells at wholesale_price; every other channel at retail_price. */
export function channelPrice(product: Product, channel: Channel): number {
  return channel === "WHOLESALE" ? product.wholesale_price : product.retail_price
}

type LinePatch = Partial<Omit<Line, "key">>

export type Action =
  | { type: "channel"; channel: Channel; products: Map<number, Product> }
  | { type: "customer"; value: string }
  | { type: "pickProduct"; key: number; product: Product }
  | { type: "line"; key: number; patch: LinePatch }
  | { type: "price"; key: number; value: number }
  | { type: "addLine"; key: number }
  | { type: "removeLine"; key: number }
  /** `open: false` removes the discount with everything typed in it. */
  | { type: "orderDiscount"; patch: Partial<OrderDiscountForm> }
  | { type: "shipping"; value: number | null }
  | { type: "kit"; choice: KitChoice }
  | { type: "fee"; value: number }
  | { type: "payment"; choice: PaymentChoice }
  /** Switching to manual starts from the fee the API computed (`fee`), so the owner edits, not retypes. */
  | { type: "feeMode"; mode: "auto" | "manual"; fee?: number }
  | { type: "reference"; value: string }
  | { type: "paidDate"; value: string | null }
  /** `value` is the picked sale day; `today` is the store's day (picking today stores null). */
  | { type: "orderDate"; value: string; today: string }
  | { type: "moneyInvalid"; field: MoneyField; invalid: boolean }
  | { type: "status"; status: SaleStatus }
  | { type: "postage"; value: number }
  | { type: "notes"; value: string }
  | { type: "submitStart" }
  | { type: "submitError"; issue: ServerIssue }
  | { type: "submitSuccess"; result: OrderDetail }
  | { type: "reset"; firstLineKey: number }

function edit(state: FormState, patch: Partial<FormState>): FormState {
  // Any edit invalidates what the server said about the previous submission.
  return { ...state, ...patch, serverIssue: null }
}

function withoutFields(invalid: MoneyField[], drop: (f: MoneyField) => boolean): MoneyField[] {
  const kept = invalid.filter((f) => !drop(f))
  return kept.length === invalid.length ? invalid : kept
}

/** True while a money field holds text that gives no exact Rial amount, or the percent is not one: the order can't be submitted. */
export function moneyBlocked(state: FormState): boolean {
  return state.invalidMoney.length > 0 || percentInvalid(state.orderDiscount)
}

function patchLine(lines: Line[], key: number, patch: LinePatch): Line[] {
  return lines.map((l) => (l.key === key ? { ...l, ...patch } : l))
}

export function reducer(state: FormState, action: Action): FormState {
  switch (action.type) {
    case "channel":
      // An edit keeps the order's channel (PATCH /orders/{id} has no channel).
      if (state.editOf != null) return state
      // §5: shipping and kit fall back to the new channel's defaults, and
      // every line whose price wasn't typed by hand is re-priced.
      const repriced = new Set<MoneyField>()
      const lines = state.lines.map((l) => {
        const p = l.productId == null ? undefined : action.products.get(l.productId)
        if (!p || l.priceEdited) return l
        repriced.add(priceField(l.key))
        return { ...l, unitPrice: channelPrice(p, action.channel) }
      })
      return edit(state, {
        channel: action.channel,
        shipping: null,
        kit: { kind: "default" },
        // The new channel's default method, with its fee computed again.
        payment: { kind: "default" },
        feeMode: "auto",
        lines,
        // Shipping and re-priced lines got fresh exact values.
        invalidMoney: withoutFields(state.invalidMoney, (f) => f === "shipping" || repriced.has(f)),
      })
    case "customer":
      return edit(state, { customerName: action.value })
    case "pickProduct":
      return edit(state, {
        lines: patchLine(state.lines, action.key, {
          productId: action.product.id,
          unitPrice: channelPrice(action.product, state.channel),
          priceEdited: false,
        }),
        invalidMoney: withoutFields(state.invalidMoney, (f) => f === priceField(action.key)),
      })
    case "line":
      return edit(state, {
        lines: patchLine(state.lines, action.key, action.patch),
        // Closing the discount, or a new exact amount (typed, or a reason's default), drops an inexact one.
        invalidMoney:
          action.patch.discountOpen === false || action.patch.discount !== undefined
            ? withoutFields(state.invalidMoney, (f) => f === discountField(action.key))
            : state.invalidMoney,
      })
    case "price":
      return edit(state, {
        lines: patchLine(state.lines, action.key, { unitPrice: action.value, priceEdited: true }),
      })
    case "addLine":
      return edit(state, { lines: [...state.lines, emptyLine(action.key)] })
    case "removeLine":
      return edit(state, {
        lines: state.lines.filter((l) => l.key !== action.key),
        invalidMoney: withoutFields(state.invalidMoney, (f) => f === priceField(action.key) || f === discountField(action.key)),
      })
    case "orderDiscount": {
      const closed = action.patch.open === false
      return edit(state, {
        orderDiscount: closed ? NO_ORDER_DISCOUNT : { ...state.orderDiscount, ...action.patch },
        // Removing it, switching to a percent, or a new exact amount drops an inexact amount typed in it.
        invalidMoney:
          closed || action.patch.mode === "percent" || action.patch.amount !== undefined
            ? withoutFields(state.invalidMoney, (f) => f === "orderDiscount")
            : state.invalidMoney,
      })
    }
    case "shipping":
      return edit(state, { shipping: action.value })
    case "kit":
      return edit(state, { kit: action.choice })
    case "fee":
      return edit(state, { fee: action.value })
    case "payment":
      // Another method: its own fee, computed again (a manual override was for the old one).
      return edit(state, {
        payment: action.choice,
        feeMode: "auto",
        invalidMoney: withoutFields(state.invalidMoney, (f) => f === "fee"),
      })
    case "feeMode":
      return edit(state, {
        feeMode: action.mode,
        fee: action.fee ?? state.fee,
        // Back to automatic drops whatever was typed in the manual field.
        invalidMoney: action.mode === "auto" ? withoutFields(state.invalidMoney, (f) => f === "fee") : state.invalidMoney,
      })
    case "reference":
      return edit(state, { reference: action.value })
    case "paidDate":
      return edit(state, { paidDate: action.value })
    case "orderDate": {
      const orderDate = action.value === action.today ? null : action.value
      // A payment day picked before the new sale day no longer makes sense:
      // fall back to "follow the order" (the server rule stays as it was).
      const paidDate = state.paidDate != null && action.value > state.paidDate ? null : state.paidDate
      return edit(state, { orderDate, paidDate })
    }
    case "moneyInvalid": {
      const has = state.invalidMoney.includes(action.field)
      if (has === action.invalid) return state
      return edit(state, {
        invalidMoney: action.invalid ? [...state.invalidMoney, action.field] : withoutFields(state.invalidMoney, (f) => f === action.field),
      })
    }
    case "status":
      // An edit keeps the order's status (it changes on the order screen).
      if (state.editOf != null) return state
      // DRAFT and PENDING aren't paid: no payment day.
      return edit(state, { status: action.status, paidDate: PAID.includes(action.status) ? state.paidDate : null })
    case "postage":
      return edit(state, { postage: action.value })
    case "notes":
      return edit(state, { notes: action.value })
    case "submitStart":
      return { ...state, saving: true, serverIssue: null }
    case "submitError":
      return { ...state, saving: false, serverIssue: action.issue }
    case "submitSuccess":
      return { ...state, saving: false, result: action.result }
    case "reset":
      return initialState(action.firstLineKey)
  }
}

/**
 * The method the order will use. An explicit choice wins; "default" is the
 * channel's default_payment_method_id (none if unset). `methods` is every
 * method, inactive ones included, or null when the list couldn't be loaded.
 */
export function resolveMethod(
  choice: PaymentChoice,
  channelDefaultId: number | null,
  methods: PaymentMethod[] | null
): ResolvedMethod {
  const id = choice.kind === "method" ? choice.id : choice.kind === "default" ? channelDefaultId : null
  if (id == null) return { kind: "none" }
  const method = methods?.find((m) => m.id === id)
  if (!method) return { kind: "unavailable", id }
  if (method.is_active !== 1) return { kind: "inactive", method, isDefault: choice.kind === "default" }
  return { kind: "method", method }
}

/** The order's own local day: its order date, or today (the store's day, see buildOrderBody). */
export const orderDay = (state: FormState, today: string): string => state.orderDate ?? today

/** The payment day the form shows and the server will store: the picked day, else the order's day. */
export const paidDay = (state: FormState, today: string): string => state.paidDate ?? orderDay(state, today)

/**
 * paid_date for the body: only for PAID / COMPLETED. Omitted only when the
 * order is dated today and paid today — then the server's default (the
 * order's local day = today) is exactly what the form showed; otherwise the
 * shown day is sent explicitly, so what is stored always equals what was shown.
 */
export function paidDateForBody(state: FormState, today: string): string | undefined {
  if (!PAID.includes(state.status)) return undefined
  const day = paidDay(state, today)
  return day === today && orderDay(state, today) === today ? undefined : day
}

/**
 * The POST /orders body. `resolved` is resolveMethod's answer (only "method"
 * can be submitted: a sale always has a payment method). `today` is the STORE's calendar day
 * ("YYYY-MM-DD" in settings.timezone, lib/store-day.ts storeToday — the zone
 * the backend's today_local uses), read at submit time, never the browser's
 * local day. Notes are omitted.
 */
export function buildOrderBody(state: FormState, resolved: ResolvedMethod, today: string): OrderCreate {
  // derive() already disables saving; this is the last line of defence.
  if (moneyBlocked(state)) throw new Error("An amount isn't exact; the order can't be submitted.")
  if (resolved.kind !== "method") {
    throw new Error("A sale needs a usable payment method; the order can't be submitted.")
  }
  const method = resolved.method
  const reference = state.reference.trim()
  const paid = paidDateForBody(state, today)
  const customer = state.customerName.trim()
  const orderDiscount = orderDiscountRequest(state.orderDiscount)
  return {
    channel: state.channel,
    items: state.lines.map((l) => {
      const discount = l.discountOpen ? l.discount : 0
      return {
        product_id: l.productId as number,
        quantity: l.qty,
        unit_price: l.unitPrice,
        discount_amount: discount,
        ...lineReasonBody(discount, { reasonId: l.discountReasonId, reason: l.discountReason }),
      }
    }),
    ...(orderDiscount ? { order_discount: orderDiscount } : {}),
    customer_name: customer || null,
    // null = channel default; a number (including 0) is an override.
    shipping_charge: state.shipping,
    packaging_kit_id:
      state.kit.kind === "default" ? "default" : state.kit.kind === "none" ? null : state.kit.id,
    // No actual-postage entry on this screen: always the channel default.
    postage_cost: null,
    // The resolved method, explicitly (the same one the fee preview used); a sale always has one.
    payment_method_id: method.id,
    // null = the backend computes the fee from the method; an integer (0 too) is an override.
    transaction_fee: state.feeMode === "auto" ? null : state.fee,
    payment_reference: reference || null,
    status: state.status,
    ...(state.orderDate ? { order_date: state.orderDate } : {}),
    ...(paid ? { paid_date: paid } : {}),
  }
}

/** The kit the form picks, as an id (null = none): "default" is the channel's default kit. */
export function kitIdOf(state: FormState, catalog: Catalog): number | null {
  if (state.kit.kind === "kit") return state.kit.id
  if (state.kit.kind === "none") return null
  return catalog.settings.channels[state.channel]?.default_packaging_kit_id ?? null
}

/** The edit form reduced to what PATCH /orders/{id} can change (lib/order-edit.ts fullEditBody). */
export function fullEditForm(state: FormState, catalog: Catalog, resolved: ResolvedMethod, today: string): FullEditForm {
  return {
    orderDay: orderDay(state, today),
    paid: PAID.includes(state.status),
    paidDay: paidDay(state, today),
    methodId: resolved.kind === "method" ? resolved.method.id : null,
    shipping: state.invalidMoney.includes("shipping") ? null : (state.shipping ?? defaultShipping(state, catalog)),
    postage: state.invalidMoney.includes("postage") ? null : state.postage,
    kitId: kitIdOf(state, catalog),
    lines: state.lines.map((l) => ({
      productId: l.productId as number,
      qty: l.qty,
      unitPrice: l.unitPrice,
      discount: l.discountOpen ? l.discount : 0,
      discountReasonId: l.discountOpen ? l.discountReasonId : null,
      discountReason: l.discountOpen ? l.discountReason : "",
    })),
    orderDiscount: orderDiscountRequest(state.orderDiscount),
    manualFee: state.feeMode === "manual" ? state.fee : null,
    reference: state.reference,
    customerName: state.customerName,
    notes: state.notes,
  }
}

export function productMap(catalog: Catalog): Map<number, Product> {
  return new Map(catalog.products.map((p) => [p.id, p]))
}
