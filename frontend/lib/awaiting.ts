/**
 * Orders waiting for materials («در انتظار متریال», accounting-rules section 25): pure helpers with no React and no API
 * calls, so `npm test` can run them. The sale form's stock check and the «ثبت در انتظار متریال» body; the waiting
 * page's selection («ساخت و ارسال» takes the ticked orders, the oldest-first suggestion is preselected); how a refused
 * fulfilment is read; and the warning when a normal sale takes stock that waiting orders need. The rules themselves
 * live in db/awaiting.py, which stays the judge: nothing here decides what the backend will accept.
 */

import { type CodedError, detailNum, detailStr, hasCode } from "./error-codes.ts"

/** db/awaiting.py FULFIL_MAX. */
export const FULFIL_MAX = 200

// ----------------------------------------------------------------------------------------------- the sale form

export type StockCheckLine = { productId: number | null; qty: number }
export type KitPick = { kind: "default" } | { kind: "none" } | { kind: "kit"; id: number }

/**
 * The lines the stock check can be asked about: every line has a product and a quantity of at least 1 (the form's own
 * validation reports anything else). null = nothing to check yet.
 */
export function checkableLines(lines: readonly StockCheckLine[]): { product_id: number; quantity: number }[] | null {
  if (lines.length === 0) return null
  const out: { product_id: number; quantity: number }[] = []
  for (const l of lines) {
    if (l.productId == null || !Number.isInteger(l.qty) || l.qty < 1) return null
    out.push({ product_id: l.productId, quantity: l.qty })
  }
  return out
}

/** A stable key of what the stock check was asked, so a changed form asks again and an unchanged one does not. */
export function checkKey(channel: string, lines: readonly StockCheckLine[], kit: KitPick): string | null {
  const items = checkableLines(lines)
  if (items == null) return null
  const kitKey = kit.kind === "kit" ? String(kit.id) : kit.kind
  return JSON.stringify([channel, items, kitKey])
}

/** The POST /orders/stock-check body ("default" = the channel's default kit, null = none, a number = that kit). */
export function stockCheckBody(channel: string, lines: readonly StockCheckLine[], kit: KitPick) {
  const items = checkableLines(lines)
  if (items == null) return null
  return {
    channel,
    items,
    packaging_kit_id: kit.kind === "default" ? ("default" as const) : kit.kind === "none" ? null : kit.id,
  }
}

/**
 * The status a sale waits under: PENDING and PAID stay, COMPLETED waits as PAID (nothing was sent), a DRAFT cannot wait
 * (it takes nothing from stock anyway). null = this status cannot be recorded as waiting.
 */
export function waitingStatus(status: string): "PENDING" | "PAID" | null {
  if (status === "PENDING" || status === "PAID") return status
  if (status === "COMPLETED") return "PAID"
  return null
}

/**
 * The POST /orders body of a sale recorded as waiting: the form's body with the waiting status, no postage (it is the
 * estimate of the day the order is fulfilled) and `awaiting_materials`. A COMPLETED form waits as PAID and keeps its
 * paid day; a DRAFT form cannot wait (throws: the screen never offers it).
 */
export function waitingBody<T extends { status?: string; postage_cost?: number | null }>(body: T) {
  const status = waitingStatus(body.status ?? "")
  if (status == null) throw new Error("A draft cannot be recorded as waiting for materials.")
  return { ...body, status, postage_cost: null, awaiting_materials: true as const }
}

// ----------------------------------------------------------------------------------------------- the waiting page

/** The waiting-order fields the page reads (AwaitingOrder fits). */
export type WaitingRow = {
  id: number
  invoice_number: string | null
  fifo_fulfillable: number
  problem: string | null
}

export type Selection = ReadonlySet<number>

/** The oldest-first suggestion: every order the backend marked «قابل ارسال». */
export function preselect(rows: readonly WaitingRow[]): Set<number> {
  return new Set(rows.filter((r) => r.fifo_fulfillable === 1).map((r) => r.id))
}

/** The selection with `id` ticked, or unticked if it was ticked. Never mutates. */
export function toggle(ids: Selection, id: number): Set<number> {
  const next = new Set(ids)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  return next
}

/** The selection kept to the orders the list still holds (after a refresh, a fulfilled order is gone). */
export function keepListed(ids: Selection, rows: readonly WaitingRow[]): Set<number> {
  const held = new Set(rows.map((r) => r.id))
  return new Set([...ids].filter((id) => held.has(id)))
}

export type FulfilPlan = {
  /** The ticked orders the list holds, in the list's order (oldest first). */
  chosen: WaitingRow[]
  /** The chosen ones the backend marked «cannot be fulfilled whatever the stock» (a missing recipe or cost). */
  withProblem: WaitingRow[]
  /** The chosen ones the oldest-first suggestion did not mark: they may still fit, the backend decides. */
  unsuggested: WaitingRow[]
  tooMany: boolean
  /** Something is chosen, nothing has a problem, and not more than FULFIL_MAX. */
  canRun: boolean
}

export function planFulfil(rows: readonly WaitingRow[], ids: Selection): FulfilPlan {
  const chosen = rows.filter((r) => ids.has(r.id))
  const withProblem = chosen.filter((r) => r.problem != null)
  const unsuggested = chosen.filter((r) => r.problem == null && r.fifo_fulfillable !== 1)
  const tooMany = chosen.length > FULFIL_MAX
  return { chosen, withProblem, unsuggested, tooMany, canRun: chosen.length > 0 && withProblem.length === 0 && !tooMany }
}

/** The POST /orders/fulfil-preview and /orders/fulfil body. */
export function fulfilBody(chosen: readonly { id: number }[], day: string | null) {
  return { order_ids: chosen.map((r) => r.id), ...(day ? { fulfil_date: day } : {}) }
}

export type ShortLine = { name: string; unit: string; missing: number }
export type FulfilRefusal =
  /** The stock still does not cover these orders (each after the older ones took theirs). */
  | { kind: "short"; orders: { orderId: number; invoice: string | null; shortages: ShortLine[] }[] }
  | { kind: "notAwaiting"; orderId: number | null }
  | { kind: "voided" }
  | { kind: "future" }
  | { kind: "beforeOrder"; orderId: number | null; orderDay: string | null }
  | { kind: "closed"; periodEnd: string | null }
  | { kind: "noCost"; productName: string | null }
  | { kind: "noRecipe"; productName: string | null }
  | { kind: "other" }

/** How a refused fulfilment (or a preview blocker, `{status, code, details}`) is read; never from the message text. */
export function fulfilRefusal(e: CodedError): FulfilRefusal {
  if (hasCode(e, "FULFIL_STOCK_SHORT")) {
    const raw = e.details?.orders
    const orders = Array.isArray(raw)
      ? raw.map((o) => {
          const order = o as { order_id?: number; invoice_number?: string | null; shortages?: unknown[] }
          return {
            orderId: Number(order.order_id),
            invoice: order.invoice_number ?? null,
            shortages: (order.shortages ?? []).map((s) => {
              const row = s as { item_name?: string; unit?: string; missing?: number }
              return { name: String(row.item_name ?? ""), unit: String(row.unit ?? ""), missing: Number(row.missing ?? 0) }
            }),
          }
        })
      : []
    return { kind: "short", orders }
  }
  if (hasCode(e, "ORDER_NOT_AWAITING")) return { kind: "notAwaiting", orderId: detailNum(e, "order_id") }
  if (hasCode(e, "ORDER_ALREADY_VOIDED")) return { kind: "voided" }
  if (hasCode(e, "DATE_IN_FUTURE")) return { kind: "future" }
  if (hasCode(e, "FULFIL_DATE_BEFORE_ORDER")) {
    return { kind: "beforeOrder", orderId: detailNum(e, "order_id"), orderDay: detailStr(e, "order_day") }
  }
  if (hasCode(e, "PERIOD_ALREADY_DISTRIBUTED")) return { kind: "closed", periodEnd: detailStr(e, "period_end") }
  if (hasCode(e, "PRODUCT_NO_UNIT_COST")) return { kind: "noCost", productName: detailStr(e, "product_name") }
  if (hasCode(e, "PRODUCT_NO_RECIPE")) return { kind: "noRecipe", productName: detailStr(e, "product_name") }
  return { kind: "other" }
}

/** A preview blocker `{code, details}` as a coded error, so one reader serves the preview and the write. */
export function blockerAsError(b: { code: string; details: Record<string, unknown> }): CodedError {
  return { status: 409, code: b.code as CodedError["code"], details: b.details }
}

// ----------------------------------------------------------------------------------------------- the warning

export type SaleProduct = { id: number; stock: number; madeToOrder: boolean; qty: number }
export type RecipeNeed = { material_id: number; quantity_needed: number; cost_basis: string; material_type: string }
export type KitNeed = { material_id: number; quantity: number }

/**
 * What a sale takes from stock, per item (`PRODUCT:id` / `MATERIAL:id`): a finished product its quantity; a
 * made-to-order line the finished units it has (the rest is made from `recipes`, PER_UNIT × the units to make and
 * PER_BATCH once); the kit its materials once. A mirror of db/stock_take.py's needs, used only for the warning.
 */
export function saleNeeds(
  products: readonly SaleProduct[],
  recipes: Readonly<Record<number, readonly RecipeNeed[] | undefined>>,
  kit: readonly KitNeed[]
): Map<string, number> {
  const needs = new Map<string, number>()
  const add = (key: string, qty: number) => needs.set(key, (needs.get(key) ?? 0) + qty)
  const byProduct = new Map<number, SaleProduct>()
  for (const p of products) {
    const seen = byProduct.get(p.id)
    byProduct.set(p.id, seen ? { ...seen, qty: seen.qty + p.qty } : p)
  }
  for (const p of byProduct.values()) {
    if (!p.madeToOrder) {
      add(`PRODUCT:${p.id}`, p.qty)
      continue
    }
    const fromStock = Math.min(p.stock, p.qty)
    const toMake = p.qty - fromStock
    if (fromStock > 0) add(`PRODUCT:${p.id}`, fromStock)
    if (toMake > 0) {
      for (const r of recipes[p.id] ?? []) {
        if (r.material_type !== "STOCK") continue
        add(`MATERIAL:${r.material_id}`, r.cost_basis === "PER_BATCH" ? r.quantity_needed : r.quantity_needed * toMake)
      }
    }
  }
  for (const k of kit) add(`MATERIAL:${k.material_id}`, k.quantity)
  return needs
}

/** The shopping-list fields the warning reads (ShoppingItem fits). */
export type WaitingNeed = { item_type: string; item_id: number; item_name: string; unit: string; needed: number; in_stock: number }
export type Overlap = { name: string; unit: string; waitingNeeds: number; afterSale: number }

const EPS = 1e-9

/**
 * The items this sale takes that the orders waiting for materials also need, and that the sale leaves short for
 * them: stock − the sale's take < what the waiting orders need. A warning only: stock is never reserved.
 */
export function waitingOverlap(needs: ReadonlyMap<string, number>, waiting: readonly WaitingNeed[]): Overlap[] {
  const out: Overlap[] = []
  for (const w of waiting) {
    const take = needs.get(`${w.item_type}:${w.item_id}`)
    if (take == null || take <= 0 || w.needed <= 0) continue
    const afterSale = w.in_stock - take
    if (afterSale + EPS < w.needed) out.push({ name: w.item_name, unit: w.unit, waitingNeeds: w.needed, afterSale })
  }
  return out
}
