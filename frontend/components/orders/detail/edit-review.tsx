"use client"

import * as React from "react"
import { PreviewError } from "@/components/common/preview-error"
import { ArrowLeft, ClipboardCheck } from "lucide-react"
import { InlineMessage } from "@/components/record-sale/primitives"
import { ApiError, getEditPreview, type OrderEditBody, type OrderEditPreview, type PaymentMethod } from "@/lib/api"
import { formatJalali } from "@/lib/jalali"
import { formatMoney, formatUnitCost } from "@/lib/money"
import { DAY_FIELDS, MONEY_FIELDS, editBlockerRefusal, editInputError } from "@/lib/order-edit"
import { formatQuantity } from "@/lib/persian-numbers"
import { D } from "../copy"
import { orderDiscountNote } from "../order-figures"
import { ConfirmShell } from "./confirm-shell"

/** Names for the ids a preview carries (payment methods and kits). */
export type ReviewNames = { methods: PaymentMethod[] | null; kits: { id: number; name: string }[] }

const MONEY_FIGURES = ["customer_total", "profit", "settlement_amount", "cogs", "packaging_cost"]
const DAY_FIGURES = ["order_day", "expected_settlement_date"]

/** One value of the before → after list, shown in its unit. */
export function shown(field: string, value: unknown, names: ReviewNames): string {
  if (field === "packaging_kit_id") {
    return value == null ? D.editNoKit : (names.kits.find((k) => k.id === value)?.name ?? String(value))
  }
  if (value == null || value === "") return D.editNone
  if (MONEY_FIELDS.includes(field) || MONEY_FIGURES.includes(field)) {
    return typeof value === "number" ? formatMoney(value) : String(value)
  }
  if (DAY_FIELDS.includes(field) || DAY_FIGURES.includes(field)) return formatJalali(String(value))
  if (field === "payment_method_id") return names.methods?.find((m) => m.id === value)?.name ?? String(value)
  return String(value)
}

export function BeforeAfter({ label, before, after, note }: { label: string; before: string; after: string; note?: string }) {
  return (
    <div className="flex flex-col gap-0.5 rounded-lg bg-surface-2 px-3 py-2 text-[13px] leading-[21px]">
      <span className="font-semibold text-text-2">{label}</span>
      <span className="flex flex-wrap items-center gap-x-2 tabular-nums">
        <span className="text-text-3 line-through decoration-text-3/50">{before}</span>
        <ArrowLeft className="size-3.5 shrink-0 text-text-3" aria-hidden />
        <b>{after}</b>
      </span>
      {note && <span className="text-xs text-text-3">{note}</span>}
    </div>
  )
}

/** The reasons a stock row moves (when more than one: made units, kit…) and the stocktake that counted it. */
function stockNote(s: OrderEditPreview["stock"][number]): string | undefined {
  const reasons = Object.entries(s.reasons)
  const parts = [
    reasons.length > 1
      ? D.editReasons(reasons.map(([reason, v]) => D.editReasonPart(reason, formatQuantity(v.out), formatQuantity(v.returned))))
      : undefined,
    s.counted_on ? D.editCounted(formatJalali(s.counted_on)) : undefined,
  ].filter(Boolean)
  return parts.length > 0 ? parts.join(" — ") : undefined
}

/** The order discount of a preview: «۵۸٬۴۰۰ تومان (۱۰٪ · بلک فرایدی)», or «—». */
function orderDiscountText(discount: OrderEditPreview["order_discount"]["before"]): string {
  return discount ? D.editOrderDiscountValue(formatMoney(discount.amount), orderDiscountNote(discount)) : D.editNone
}

/** Both sides compared as shown to the owner: the amount too, since a percent follows the lines. */
const orderDiscountMoved = (preview: OrderEditPreview): boolean =>
  orderDiscountText(preview.order_discount.before) !== orderDiscountText(preview.order_discount.after)

/** The edit changes something of the order: a field, a line or the order discount. */
const editsSomething = (preview: OrderEditPreview): boolean =>
  preview.changes.length > 0 || preview.lines.length > 0 || orderDiscountMoved(preview)

/** The Persian refusals of a preview. */
export function editBlockerTexts(preview: OrderEditPreview): string[] {
  return preview.blockers.map((b) => {
    const r = editBlockerRefusal(b)
    if (r) return D.editRefusal(r)
    if (b.code === "INSUFFICIENT_STOCK") {
      return D.editShortStock(String(b.details.item_name ?? ""), Number(b.details.needed ?? 0), Number(b.details.available ?? 0))
    }
    return b.code
  })
}

/**
 * What the server's edit preview says: each changed field, each changed line, the stock a kit change moves (with
 * the materials a stocktake already counted) and the figures, before → after, and every refusal.
 */
export function EditReviewBody({
  preview,
  names,
  awaiting = false,
}: {
  preview: OrderEditPreview
  names: ReviewNames
  /** An order waiting for materials (section 25): nothing it holds is in stock terms, so an edit never moves stock. */
  awaiting?: boolean
}) {
  const blockers = editBlockerTexts(preview)
  const figures = (Object.entries(preview.figures) as [string, { before: unknown; after: unknown }][]).filter(
    ([, f]) => f.before !== f.after
  )
  const nothing = !editsSomething(preview)
  return (
    <>
      {blockers.map((text) => (
        <InlineMessage key={text} severity="error">
          {text}
        </InlineMessage>
      ))}
      {nothing ? (
        <p className="text-[13px] text-text-3">{D.editNoChange}</p>
      ) : (
        <>
          <p className="text-[13px] font-semibold">{D.editReviewLead}</p>
          {preview.changes.map((c) => (
            <BeforeAfter
              key={c.field}
              label={D.editFieldName(c.field)}
              before={shown(c.field, c.before, names)}
              after={shown(c.field, c.after, names)}
            />
          ))}
          {preview.lines.map((l) => (
            <BeforeAfter
              key={l.product_id}
              label={D.editLineLabel(l.change, l.product_name)}
              before={l.before ? D.editLineValue(l.before.quantity, l.before.list_unit_price, l.before.discount_amount) : D.editLineNew}
              after={l.after ? D.editLineValue(l.after.quantity, l.after.list_unit_price, l.after.discount_amount) : D.editLineGone}
            />
          ))}
          {orderDiscountMoved(preview) && (
            <BeforeAfter
              label={D.orderDiscount}
              before={orderDiscountText(preview.order_discount.before)}
              after={orderDiscountText(preview.order_discount.after)}
            />
          )}
        </>
      )}
      {awaiting && !nothing && <p className="text-xs text-text-3">{D.editNoStockEffect}</p>}
      {preview.stock.length > 0 && (
        <>
          <p className="text-[13px] font-semibold">{D.editStockLead}</p>
          {preview.stock.map((s) => (
            <BeforeAfter
              key={`${s.item_type}${s.item_id}`}
              label={D.editStockLine(s.name, formatQuantity(s.out), formatQuantity(s.returned), s.unit ?? D.editUnitProduct)}
              before={s.unit_cost_before == null ? D.editNone : formatUnitCost(s.unit_cost_before, s.cost_per)}
              after={s.unit_cost_after == null ? D.editNone : formatUnitCost(s.unit_cost_after, s.cost_per)}
              note={stockNote(s)}
            />
          ))}
        </>
      )}
      {figures.length > 0 && (
        <>
          <p className="text-[13px] font-semibold">{D.editFiguresLead}</p>
          {figures.map(([name, f]) => (
            <BeforeAfter
              key={name}
              label={D.editFigureName(name)}
              before={shown(name, f.before, names)}
              after={shown(name, f.after, names)}
            />
          ))}
        </>
      )}
    </>
  )
}

/** An error carries the specific reason when the server rejected the input (a future date, a duplicate line…). */
type Load = { status: "loading" } | { status: "error"; reason: string | null; error: unknown } | { status: "ready"; preview: OrderEditPreview }

/**
 * The review step of the full edit page: asks the server what `body` would do, shows it, and saves only when
 * nothing refuses it.
 */
export function EditReviewDialog({
  open,
  onOpenChange,
  orderId,
  invoice,
  body,
  names,
  mobile,
  busy,
  onSave,
  awaiting = false,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** An order waiting for materials: the review says an edit has no effect on stock. */
  awaiting?: boolean
  orderId: number
  invoice: string
  body: OrderEditBody
  names: ReviewNames
  mobile: boolean
  busy: boolean
  onSave: () => void
}) {
  const [load, setLoad] = React.useState<Load>({ status: "loading" })
  const [attempt, setAttempt] = React.useState(0)
  const key = open ? `${attempt}|${JSON.stringify(body)}` : null
  const [loadedKey, setLoadedKey] = React.useState<string | null>(null)
  if (key !== null && loadedKey !== key) {
    setLoadedKey(key)
    setLoad({ status: "loading" })
  }
  React.useEffect(() => {
    if (key === null) return
    let cancelled = false
    getEditPreview(orderId, JSON.parse(key.slice(key.indexOf("|") + 1)) as OrderEditBody).then(
      (preview) => !cancelled && setLoad({ status: "ready", preview }),
      (error: unknown) => {
        if (cancelled) return
        const input = error instanceof ApiError ? editInputError(error) : null
        setLoad({ status: "error", reason: input ? D.editInputText(input) : null, error })
      }
    )
    return () => {
      cancelled = true
    }
  }, [key, orderId])

  const ready =
    load.status === "ready" &&
    load.preview.blockers.length === 0 &&
    editsSomething(load.preview)
  return (
    <ConfirmShell
      open={open}
      onOpenChange={onOpenChange}
      mobile={mobile}
      busy={busy}
      danger={false}
      icon={ClipboardCheck}
      title={D.editTitle(invoice)}
      subtitle={D.editReviewSubtitle}
      confirmLabel={D.editSave}
      confirmDisabled={!ready}
      onConfirm={onSave}
      width={600}
    >
      {load.status === "loading" && <p className="text-[13px] text-text-3">{D.editLoading}</p>}
      {load.status === "error" &&
        (load.reason ? (
          <InlineMessage severity="error">{load.reason}</InlineMessage>
        ) : (
          <PreviewError error={load.error} fallback={D.editPreviewFailed} onRetry={() => setAttempt((a) => a + 1)} />
        ))}
      {load.status === "ready" && <EditReviewBody preview={load.preview} names={names} awaiting={awaiting} />}
    </ConfirmShell>
  )
}
