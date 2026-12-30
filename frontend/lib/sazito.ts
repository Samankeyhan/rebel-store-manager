/**
 * Sazito's orders: the tab «از سازیتو» and the section «سازیتو» of the settings (accounting-rules section 29): pure helpers with
 * no React and no API calls, so `npm test` can run them. What a waiting order still needs before «تأیید و ثبت», and what changed on Sazito after the decision, line by line. The rules live in
 * db/sazito_orders.py, which stays the judge: a card that looks ready may still be refused.
 */

import { toLatinDigits } from "./persian-numbers.ts"

export type IssueKind = "BLOCK" | "ACCEPT" | "CHOOSE"
export type Issue<C extends string = string> = { code: C; kind: IssueKind }

/** What the manager gives on the card. `kit`: undefined = not chosen yet, null = «بدون بسته‌بندی». */
export type Choice = {
  kit: number | null | undefined
  methodId: number | null
  reasonId: number | null
  /** Why items have a sale price. Never filled in by itself, not even with the suggestion. */
  saleReasonId: number | null
  accepted: readonly string[]
}

export const NO_CHOICE: Choice = { kit: undefined, methodId: null, reasonId: null, saleReasonId: null, accepted: [] }

/** What a card opens with: the suggested packaging already picked, when it can still be picked. The manager may change it. */
export const firstChoice = (suggested: number | null, kitIds: readonly number[]): Choice => ({
  ...NO_CHOICE,
  kit: suggested != null && kitIds.includes(suggested) ? suggested : undefined,
})

/** The choice without what was archived meanwhile: its button would show nothing chosen, so it must count as not chosen. */
export function stillThere(choice: Choice, kits: readonly number[], methods: readonly number[], reasons: readonly number[]): Choice {
  const listed = (id: number | null, ids: readonly number[]) => (id != null && ids.includes(id) ? id : null)
  return {
    ...choice,
    kit: choice.kit == null || kits.includes(choice.kit) ? choice.kit : undefined,
    methodId: listed(choice.methodId, methods),
    reasonId: listed(choice.reasonId, reasons),
    saleReasonId: listed(choice.saleReasonId, reasons),
  }
}

const letters = (name: string) => name.replace(/[^\p{L}\p{N}]/gu, "").toLowerCase()

/**
 * Sazito's own name of a line whose product in the app is called something else; null when they agree. Without it an item that
 * was given the wrong product looks right on the card. Spaces, half-spaces and signs are no difference.
 */
export function otherName(title: string, productName: string | null | undefined): string | null {
  return productName != null && letters(productName) !== letters(title) ? title : null
}

/** Refusals that mean the card on the screen is old: it was decided elsewhere, or changed. Why, so that the page can say it. */
export function isStale(code: string | null | undefined): code is "SAZITO_ORDER_CHANGED" | "SAZITO_ORDER_WRONG_STATE" | "SAZITO_ORDER_BLOCKED" {
  return code === "SAZITO_ORDER_CHANGED" || code === "SAZITO_ORDER_WRONG_STATE" || code === "SAZITO_ORDER_BLOCKED"
}

/**
 * Runs one decision with its buttons locked. After it was made they stay locked: the card stands there until the list is read
 * again, and one more click would answer "already decided" over the message that it was recorded. A refusal unlocks them.
 */
export async function decideOnce(lock: (locked: boolean) => void, decide: () => Promise<void>, refused: (e: unknown) => unknown): Promise<void> {
  lock(true)
  try {
    await decide()
  } catch (e) {
    await refused(e)
    lock(false)
  }
}

/** After a decision, until the list was read again, and a moment longer. */
const DECIDED_MS = 3000
const MOVED_MS = 700

/**
 * When a card goes, the next one slides under the pointer: the second half of a slow double click would decide that order too.
 * So no card takes a decision until the cards stand still again. `now` is given by the tests.
 */
export function cardsMoving(now: () => number = Date.now) {
  let until = 0
  return {
    decided: () => void (until = now() + DECIDED_MS),
    /** The list was read again; it matters only after a decision, never when somebody just comes back to the page. */
    redrawn: () => void (until = until > now() ? now() + MOVED_MS : until),
    moving: () => now() < until,
  }
}

export type Readiness<C extends string> = {
  /** Solved somewhere else (a product to map, a payment to approve): no button until then. */
  blocks: C[]
  /** Asked on the card itself and not answered yet. */
  open: (C | "KIT")[]
  ready: boolean
}

export function readiness<C extends string>(issues: readonly Issue<C>[], choice: Choice): Readiness<C> {
  const blocks = issues.filter((i) => i.kind === "BLOCK").map((i) => i.code)
  const answered = (issue: Issue<C>) =>
    issue.kind === "ACCEPT"
      ? choice.accepted.includes(issue.code)
      : issue.code === "PAYMENT_METHOD"
        ? choice.methodId != null
        : issue.code === "DISCOUNT_REASON"
          ? choice.reasonId != null
          : issue.code === "SALE_REASON" && choice.saleReasonId != null
  const open: (C | "KIT")[] = issues.filter((i) => i.kind !== "BLOCK" && !answered(i)).map((i) => i.code)
  if (choice.kit === undefined) open.push("KIT")
  return { blocks, open, ready: blocks.length === 0 && open.length === 0 }
}

/** The body of the confirmation; null while the packaging is not chosen (it has no default on purpose). */
export function confirmBody<C extends string>(fingerprint: string, issues: readonly Issue<C>[], choice: Choice, awaiting: boolean) {
  if (choice.kit === undefined) return null
  return {
    fingerprint,
    packaging_kit_id: choice.kit,
    payment_method_id: choice.methodId,
    order_discount_reason_id: choice.reasonId,
    sale_reason_id: choice.saleReasonId,
    // Only what this version of the order asks for: a tick on a question that is gone means nothing.
    accept: issues.filter((i) => i.kind === "ACCEPT" && choice.accepted.includes(i.code)).map((i) => i.code),
    awaiting_materials: awaiting,
  }
}

// ----------------------------------------------------------------------------------------------- what changed

export type ChangedLine = { variant_id: number | null; title: string; quantity: number; price: number; raw_price: number }
export type Change = { field: string; before: unknown; after: unknown }

const MONEY = new Set(["net", "discount", "credit", "coupon", "shipping", "vat", "adjustment", "total", "paid"])
const LISTS = new Set(["codes", "payment_codes"])
const FLAGS = new Set(["is_cancelled", "is_paid"])

export type ChangeRow =
  | { kind: "money"; field: string; before: number; after: number }
  | { kind: "text"; field: string; before: string | null; after: string | null }
  /** Cancelled or not, paid or not. */
  | { kind: "flag"; field: string; before: boolean; after: boolean }
  /** A product of the order; null = it was not there, or is not there any more. `price`: the unit price differs too. */
  | { kind: "line"; title: string; before: ChangedLine | null; after: ChangedLine | null; price: boolean }

const text = (value: unknown): string | null => {
  if (Array.isArray(value)) return value.length > 0 ? value.join("، ") : null
  return typeof value === "string" && value !== "" ? value : null
}

/** One line per variant and price: Sazito may hold a product on two lines. */
function lineRows(before: readonly ChangedLine[], after: readonly ChangedLine[]): ChangeRow[] {
  const keyOf = (l: ChangedLine) => (l.variant_id == null ? `t:${l.title}` : `v:${l.variant_id}`)
  const group = (lines: readonly ChangedLine[]) => {
    const found = new Map<string, ChangedLine[]>()
    for (const l of lines) found.set(keyOf(l), [...(found.get(keyOf(l)) ?? []), l])
    return found
  }
  const old = group(before)
  const now = group(after)
  const rows: ChangeRow[] = []
  for (const key of new Set([...old.keys(), ...now.keys()])) {
    const a = old.get(key) ?? []
    const b = now.get(key) ?? []
    for (let i = 0; i < Math.max(a.length, b.length); i++) {
      const [x, y] = [a[i] ?? null, b[i] ?? null]
      const price = x != null && y != null && (x.price !== y.price || x.raw_price !== y.raw_price)
      if (x && y && x.quantity === y.quantity && !price) continue
      rows.push({ kind: "line", title: (y ?? x)!.title, before: x, after: y, price })
    }
  }
  return rows
}

/** Is a cancellation among the changes (the order was cancelled after the decision)? */
export const wasCancelled = (changes: readonly Change[]): boolean =>
  changes.some((c) => c.field === "is_cancelled" && c.after === 1)

/** The rows of «قبل ← بعد»: cancelled or paid first, then products, amounts and texts. */
export function changeRows(changes: readonly Change[]): ChangeRow[] {
  const flags: ChangeRow[] = []
  const lines: ChangeRow[] = []
  const money: ChangeRow[] = []
  const texts: ChangeRow[] = []
  for (const { field, before, after } of changes) {
    if (FLAGS.has(field)) flags.push({ kind: "flag", field, before: before === 1, after: after === 1 })
    else if (field === "lines") lines.push(...lineRows(before as ChangedLine[], after as ChangedLine[]))
    else if (MONEY.has(field)) money.push({ kind: "money", field, before: Number(before), after: Number(after) })
    else if (LISTS.has(field) || typeof before === "string" || typeof after === "string")
      texts.push({ kind: "text", field, before: text(before), after: text(after) })
  }
  return [...flags, ...lines, ...money, ...texts]
}

// ----------------------------------------------------------------------------------------------- products

export type VariantRow = { variant_id: number; title: string; product_id: number | null; suggested_product_id: number | null }

/** Those that wait for a product first (an order may be held up by them); inside, as the server gave them. */
export function byNeed<T extends VariantRow>(rows: readonly T[]): T[] {
  return [...rows.filter((r) => r.product_id == null), ...rows.filter((r) => r.product_id != null)]
}

/** What the picker shows before anyone touched it. */
export const preselected = (row: VariantRow): number | null => row.product_id ?? row.suggested_product_id

// ----------------------------------------------------------------------------------------------- the start

/** The number of an "HTTP_503" that a read of Sazito ended with; null for any other code. */
export function httpStatus(code: string): number | null {
  const m = /^HTTP_(\d{3})$/.exec(code)
  return m ? Number(m[1]) : null
}

/** A typed time ("9:05", «۹:۰۵») as "09:05"; null when it is not one. */
export function readTime(typed: string): string | null {
  const m = /^(\d{1,2}):(\d{2})$/.exec(toLatinDigits(typed).trim())
  if (!m || Number(m[1]) > 23 || Number(m[2]) > 59) return null
  return `${m[1].padStart(2, "0")}:${m[2]}`
}
