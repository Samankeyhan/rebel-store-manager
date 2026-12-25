/**
 * Pure derivations from form state: per-line view data, the validation rules
 * (design §4 V1–V5, plus V6 and the made-to-order rules) and the summary
 * preview (design/logic/formulas.md §1).
 *
 * Everything here is a PREVIEW and a pre-check. POST /orders is the
 * authority: the saved order's numbers come from its response, and its
 * errors are shown as returned (see classifyOrderError in record-sale.tsx).
 */

import type { Catalog, PaymentMethod } from "@/lib/api"
import { categoryPath } from "@/lib/category-path"
import { recipeBatchTotal, type RecipeLine } from "@/lib/costing"
import { linesMoved } from "@/lib/order-edit"
import { methodBlock } from "@/lib/payment-methods"
import { orderDiscountAmount, percentInvalid } from "@/lib/order-discount"
import { formatNumber, formatQuantity, toPersianDigits } from "@/lib/persian-numbers"
import { CHANNELS, T } from "./copy"
import { channelPrice, defaultShipping, itemsNetOf, orderTotal, type FormState, type Kit, type Line, type Product, type ResolvedMethod } from "./state"
import type { FeePreview } from "./use-fee-preview"

export type RecipeState =
  | { status: "loading" }
  /** The recipe lines; `missing` = materials with cost 0 ("not entered"), which make the cost incomplete (a warning, never a block). */
  | { status: "ok"; lines: RecipeLine[]; missing: { id: number; name: string }[] }
  | { status: "missing" }
  /** Couldn't check (network/server). Not a block: the API decides. */
  | { status: "failed" }

export type Severity = "error" | "warn"

export type LineMessage = {
  severity: Severity
  text: string
  /** Offer «تعداد را N کن». */
  useMax?: number
  /** Offer «ذخیره به‌عنوان پیش‌نویس». */
  toDraft?: boolean
  icon: "alert" | "info" | "lock"
}

export type LineView = {
  line: Line
  index: number
  product: Product | null
  madeToOrder: boolean
  recipe: RecipeState | null
  gross: number
  net: number
  /** The channel's price for this product (for the manual-price note). */
  defaultPrice: number
  /** Help under the product select. */
  meta: string
  stockPill: { text: string; tone: "neutral" | "out" } | null
  selectError: boolean
  qtyTone: "error" | "warn" | null
  discountError: boolean
  messages: LineMessage[]
}

export type Banner =
  | { kind: "noCost"; severity: Severity; name: string }
  | { kind: "noRecipe"; severity: Severity; name: string }

export type Derived = {
  lines: LineView[]
  errors: string[]
  /** What is wrong with «تخفیف کل فاکتور», under its field; null = nothing. */
  orderDiscountError: string | null
  banners: Banner[]
  /** A made-to-order recipe check is still in flight. */
  pending: boolean
  saveDisabled: boolean
  /** Saving as «در انتظار متریال» is blocked: everything but a stock shortage (which is what waiting is for). */
  waitDisabled: boolean
  summary: Summary
}

export type Summary = {
  qtyTotal: number
  itemsGross: number
  /** The lines' own discounts. */
  discount: number
  /** The lines after their own discounts. */
  itemsNet: number
  /** «تخفیف کل فاکتور» (a percent is a preview). */
  orderDiscount: number
  /** Its percent as typed, or null for an amount. */
  orderDiscountPercent: string | null
  shipping: number
  shippingDefault: number
  shippingOverridden: boolean
  total: number
  cost: number | null
  kitName: string
  kitCost: number
  postageOn: boolean
  postage: number
  /** The fee the order will carry: the API's preview (auto), the typed fee (manual / no method), or null while the preview is pending. */
  fee: number | null
  /** "auto" = computed by the backend for the chosen method; "manual" = typed override; "none" = no method (typed, as before). */
  feeSource: "auto" | "manual" | "none"
  profit: number | null
  marginPct: number | null
  shipCost: number
  shipResult: number
  showShipEcon: boolean
}

/** The kit the order will actually use: explicit choice, else channel default. */
export function resolveKit(state: FormState, catalog: Catalog): Kit | null {
  if (state.kit.kind === "none") return null
  const id =
    state.kit.kind === "kit"
      ? state.kit.id
      : catalog.settings.channels[state.channel]?.default_packaging_kit_id ?? null
  return id == null ? null : catalog.kits.find((k) => k.id === id) ?? null
}

// Kept in state.ts (no imports) so lib tests and the verification script use the same code.
export { defaultShipping, orderTotal } from "./state"

/** What the screen knows about the order's payment method and its fee (`methods`: null when the list couldn't be loaded). */
export type PaymentView = {
  resolved: ResolvedMethod
  preview: FeePreview
  methods: PaymentMethod[] | null
  /**
   * «ویرایش سفارش»: the order's frozen figures (its lines keep their cost; the kit and the fee keep theirs until
   * a change recomputes them). A preview: the review step shows what the server will do.
   */
  frozen?: FrozenOrder
}

/** The stored figures of the order being edited (OrderDetailOut), in integer Rial. */
export type FrozenOrder = {
  /** Σ quantity × unit_cost_at_time. */
  cogs: number
  packagingCost: number
  kitId: number | null
  fee: number
  /** The customer total the fee was computed on. */
  total: number
  methodId: number | null
  /** The stored quantity per product (one line per product): what an added or removed unit is measured against. */
  quantities: Record<number, number>
  /** Waiting for materials (accounting-rules section 25): no cost is frozen, so the cost and profit are unknown. */
  waiting?: boolean
}

export function derive(
  state: FormState,
  catalog: Catalog,
  products: Map<number, Product>,
  recipes: Record<number, RecipeState>,
  payment: PaymentView
): Derived {
  // «ویرایش سفارش»: the order's stock is already taken, so the new-sale checks on stock, recipes and costs do not
  // apply to what it already holds; only units ADDED to a line get a (non-blocking) stock hint. The server decides
  // and names every refusal in the review.
  const editing = state.editOf != null
  const blocking = state.status !== "DRAFT"
  const sev: Severity = blocking ? "error" : "warn"
  const issue = state.serverIssue
  const errors: string[] = []
  const banners: Banner[] = []
  let pending = false
  let itemsGross = 0
  let discount = 0
  let qtyTotal = 0
  let cost = 0
  let costKnown = true
  let stockErrors = 0

  const lines: LineView[] = state.lines.map((line, i) => {
    const index = i + 1
    const product = line.productId == null ? null : products.get(line.productId) ?? null
    const madeToOrder = !!product?.made_to_order
    const recipe = product && madeToOrder && !editing ? recipes[product.id] ?? { status: "loading" } : null
    const gross = line.qty * line.unitPrice
    const lineDiscount = line.discountOpen ? line.discount : 0
    const messages: LineMessage[] = []
    let selectError = false
    let qtyTone: LineView["qtyTone"] = null

    itemsGross += gross
    discount += lineDiscount
    qtyTotal += line.qty

    // V1 — summary list only.
    if (!product) errors.push(T.v1(index))

    // V6 — the API rejects quantity <= 0.
    if (line.qty < 1) {
      qtyTone = "error"
      messages.push({ severity: "error", text: T.v6, icon: "alert" })
      errors.push(T.v6)
    }

    let meta: string = editing && product ? categoryPath(product) : T.pickProductHelp
    let stockPill: LineView["stockPill"] = null

    if (product && !editing) {
      const stock = product.current_stock
      if (madeToOrder) {
        // §13: made-to-order is manufactured at sale — never blocked for
        // stock, and not for a missing cost, unless it has no recipe at all.
        meta = `${categoryPath(product)} · ${T.madeToOrder}`
        if (recipe?.status === "loading") {
          pending = true
          meta += ` · ${T.recipeChecking}`
        } else if (recipe?.status === "ok") {
          meta += ` · ${recipe.missing.length > 0 ? T.recipeIncompleteMeta : T.estimatedCost(recipeBatchTotal(recipe.lines, 1))}`
        }
        // With no finished units the help line already says «ساخت هنگام فروش».
        stockPill = stock === 0 ? null : { text: T.stockPill(stock), tone: "neutral" }

        if (recipe?.status === "missing") {
          selectError = blocking
          banners.push({ kind: "noRecipe", severity: sev, name: product.name })
          messages.push(
            blocking
              ? { severity: "error", text: T.noRecipe(product.name), icon: "lock" }
              : { severity: "warn", text: T.noRecipeDraft(product.name), icon: "info" }
          )
          if (blocking) errors.push(T.noRecipeSummary(product.name))
        }
        // V3-MTO-stock: finished units are sold first; selling any of them
        // with no unit_cost is refused by the API (field "unit_cost").
        if (stock > 0 && product.unit_cost == null) {
          pushNoCost(product)
        }

        // Cost preview: finished units at unit_cost, the rest from the recipe.
        const fromStock = Math.min(stock, Math.max(line.qty, 0))
        const toMake = Math.max(line.qty, 0) - fromStock
        if (fromStock > 0) {
          if (product.unit_cost == null) costKnown = false
          else cost += fromStock * product.unit_cost
        }
        if (toMake > 0) {
          // The backend's recipe_batch_total for the units to make: PER_BATCH lines count once per sale, not per unit.
          if (recipe?.status === "ok" && recipe.missing.length === 0) cost += recipeBatchTotal(recipe.lines, toMake)
          else costKnown = false
          // Q5: an incomplete recipe is a warning only; POST /orders makes the real decision and the sale is not blocked.
          if (recipe?.status === "ok" && recipe.missing.length > 0) {
            messages.push({ severity: "warn", text: T.recipeIncomplete(product.name, recipe.missing.map((m) => m.name)), icon: "info" })
          }
        }
      } else {
        meta = categoryPath(product)
        stockPill = stock === 0 ? { text: T.outOfStock, tone: "out" } : { text: T.stockPill(stock), tone: "neutral" }

        // V2
        if (line.qty > stock) {
          qtyTone = qtyTone ?? (blocking ? "error" : "warn")
          if (blocking) {
            selectError = true
            messages.push(
              stock === 0
                ? { severity: "error", text: T.v2BlockingZero(product.name), toDraft: true, icon: "alert" }
                : {
                    severity: "error",
                    text: T.v2Blocking(`${formatNumber(stock)} عدد`, product.name),
                    useMax: stock,
                    toDraft: true,
                    icon: "alert",
                  }
            )
            errors.push(T.v2Summary(product.name))
            stockErrors += 1
          } else {
            messages.push({ severity: "warn", text: T.v2Draft(product.name, stock), icon: "info" })
          }
        }
        // V3
        if (product.unit_cost == null) pushNoCost(product)

        if (product.unit_cost == null) costKnown = false
        else cost += Math.max(line.qty, 0) * product.unit_cost
      }

      // What the API said about this product on the last submit.
      if (issue?.kind === "stock" && issue.productId === product.id && !messages.some((m) => m.useMax !== undefined || m.text === T.v2BlockingZero(product.name))) {
        selectError = true
        qtyTone = "error"
        messages.push(
          issue.available <= 0
            ? { severity: "error", text: T.v2BlockingZero(product.name), toDraft: true, icon: "alert" }
            : {
                severity: "error",
                text: T.v2Blocking(`${formatQuantity(issue.available)} عدد`, product.name),
                useMax: Number.isInteger(issue.available) ? issue.available : undefined,
                toDraft: true,
                icon: "alert",
              }
        )
      }
      if (issue?.kind === "noCost" && issue.productId === product.id && !banners.some((b) => b.kind === "noCost" && b.name === product.name)) {
        pushNoCost(product, true)
      }
      if (issue?.kind === "noRecipe" && issue.productId === product.id && !banners.some((b) => b.kind === "noRecipe" && b.name === product.name)) {
        selectError = true
        banners.push({ kind: "noRecipe", severity: "error", name: product.name })
        messages.push({ severity: "error", text: T.noRecipe(product.name), icon: "lock" })
      }
    }

    // An edit: units added beyond what the order holds are checked against the stock (a hint; the review decides).
    if (product && editing && payment.frozen) {
      const added = Math.max(line.qty, 0) - (payment.frozen.quantities[product.id] ?? 0)
      if (!madeToOrder && added > 0 && added > product.current_stock) {
        qtyTone = qtyTone ?? "warn"
        messages.push({ severity: "warn", text: T.editStockWarn(product.name, product.current_stock), icon: "info" })
      }
    }

    // V4
    const discountError = lineDiscount > gross && gross > 0
    if (discountError) {
      messages.push({ severity: "error", text: T.v4(lineDiscount, gross), icon: "alert" })
      errors.push(T.v4Summary(product?.name ?? ""))
    }

    return {
      line,
      index,
      product,
      madeToOrder,
      recipe,
      gross,
      net: gross - lineDiscount,
      defaultPrice: product ? channelPrice(product, state.channel) : 0,
      meta,
      stockPill,
      selectError,
      qtyTone,
      discountError,
      messages,
    }

    function pushNoCost(p: Product, fromServer = false) {
      const sevHere: Severity = fromServer ? "error" : sev
      banners.push({ kind: "noCost", severity: sevHere, name: p.name })
      if (sevHere === "error") {
        selectError = true
        messages.push({ severity: "error", text: T.v3Inline, icon: "lock" })
        if (!fromServer) errors.push(T.v3Summary(p.name))
      } else {
        messages.push({ severity: "warn", text: T.v3DraftInline, icon: "info" })
      }
    }
  })

  // V5
  if (state.lines.length === 0) errors.push(T.v5)
  // An edit keeps one line per product (the server refuses two).
  if (editing) {
    const seen = new Set<number>()
    for (const view of lines) {
      if (!view.product) continue
      if (seen.has(view.product.id)) {
        errors.push(T.editDuplicate(view.product.name))
        view.selectError = true
        view.messages.push({ severity: "error", text: T.editDuplicateInline, icon: "alert" })
      } else seen.add(view.product.id)
    }
  }
  // A typed amount that gives no exact Rial value (MoneyInput shows why on the field).
  if (state.invalidMoney.length > 0) errors.push(T.vMoney)
  // «تخفیف کل فاکتور»: a real percent, and never above the lines after their own discounts.
  const itemsNet = itemsNetOf(state)
  const orderDiscount = orderDiscountAmount(state.orderDiscount, itemsNet)
  const orderDiscountError = percentInvalid(state.orderDiscount)
    ? T.vPercent
    : orderDiscount > Math.max(itemsNet, 0)
      ? T.vOrderDiscount(orderDiscount, Math.max(itemsNet, 0))
      : null
  if (orderDiscountError) errors.push(orderDiscountError)
  // A payment method the API would refuse, or one we couldn't load: never sent as "no method".
  const resolved = payment.resolved
  if (!editing && resolved.kind === "inactive") errors.push(T.vMethodInactive(resolved.method.name))
  if (!editing && resolved.kind === "unavailable") errors.push(T.vMethodUnavailable)
  // A sale always has a payment method (every status, DRAFT too): none chosen blocks saving.
  const block = methodBlock(
    resolved.kind,
    payment.methods ? payment.methods.filter((m) => m.is_active === 1).length : null
  )
  if (!editing && block === "pick") errors.push(T.vMethodRequired)
  if (!editing && block === "create") errors.push(T.vNoMethods)

  const ch = catalog.settings.channels[state.channel]
  const shippingDefault = defaultShipping(state, catalog)
  const shipping = state.shipping ?? shippingDefault
  const kit = resolveKit(state, catalog)
  const frozen = editing ? payment.frozen : undefined
  // An edit keeps the kit's frozen cost until the kit changes; then today's cost, as the server will use.
  const kitCost = frozen && (kit?.id ?? null) === frozen.kitId ? frozen.packagingCost : (kit?.kit_cost ?? 0)
  const postageOn = !!ch?.applies_postage
  // An edit shows the order's own postage (the field on the form); a new sale the current estimate.
  const postage = editing ? (state.postage ?? 0) : postageOn ? catalog.postage_estimate : 0
  // An edit keeps the order's frozen cost until a line's product or quantity moves; then the server prices it (review).
  if (frozen) {
    cost = frozen.cogs
    costKnown = !frozen.waiting && !linesMoved(state.lines, frozen.quantities)
  }
  // The same function the fee preview is asked with (and that the backend's customer_total matches).
  const total = orderTotal(state, catalog)
  const feeSource: Summary["feeSource"] =
    resolved.kind !== "method" ? "none" : state.feeMode === "manual" ? "manual" : "auto"
  // An edit keeps the stored fee while nothing the fee depends on (method, total) changed.
  const methodId = resolved.kind === "method" ? resolved.method.id : null
  const feeKept = !!frozen && state.feeMode === "auto" && methodId === frozen.methodId && total === frozen.total
  const fee = feeKept
    ? frozen.fee
    : feeSource !== "auto"
      ? state.fee
      : payment.preview.status === "ready"
        ? payment.preview.fee
        : null
  // A preview mirroring the backend's profit formula; unknown until the fee is.
  const profit = costKnown && fee !== null ? total - cost - kitCost - postage - fee : null
  const shipCost = kitCost + postage

  // An edit is never saved as a draft, so no message offers it.
  const shownLines = editing
    ? lines.map((v) => ({ ...v, messages: v.messages.map((m) => ({ ...m, toDraft: false })) }))
    : lines

  return {
    lines: shownLines,
    errors,
    orderDiscountError,
    banners,
    pending,
    saveDisabled: errors.length > 0 || pending,
    waitDisabled: errors.length - stockErrors > 0 || pending,
    summary: {
      qtyTotal,
      itemsGross,
      discount,
      itemsNet,
      orderDiscount,
      orderDiscountPercent:
        state.orderDiscount.open && state.orderDiscount.mode === "percent" && state.orderDiscount.percentText.trim() !== ""
          ? toPersianDigits(state.orderDiscount.percentText.trim()).replace(".", "٫")
          : null,
      shipping,
      shippingDefault,
      shippingOverridden: state.shipping != null && state.shipping !== shippingDefault,
      total,
      cost: costKnown ? cost : null,
      kitName: kit?.name ?? T.noKit,
      kitCost,
      postageOn,
      postage,
      fee,
      feeSource,
      profit,
      marginPct: profit == null || !total ? null : Math.round((profit / total) * 100),
      shipCost,
      shipResult: shipping - shipCost,
      showShipEcon: shipping > 0 || postage > 0,
    },
  }
}

/** «وب‌سایت: ارسال ۱۸۰٬۰۰۰ · با هزینه پست · جعبه استاندارد» (mobile). */
export function channelSummaryLine(state: FormState, catalog: Catalog): string {
  const ch = catalog.settings.channels[state.channel]
  const meta = CHANNELS[state.channel]
  const ship = ch?.applies_shipping_charge
    ? T.tileShip(catalog.settings.default_shipping_charge)
    : meta.noShipTile
  const post = ch?.applies_postage ? T.tilePostOn : T.tilePostOff
  const kitId = ch?.default_packaging_kit_id ?? null
  const kit = kitId == null ? null : catalog.kits.find((k) => k.id === kitId)
  return `${meta.name}: ${ship} · ${post} · ${kit?.name ?? T.noKit}`
}
