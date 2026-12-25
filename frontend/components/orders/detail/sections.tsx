"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { Ban, CircleUserRound, Eraser, Info, Lock, PencilLine, Printer, SquarePen, Undo2 } from "lucide-react"
import { ChannelBadge, StatusBadge, statusName } from "@/components/common/status"
import { btnClass, cardClass } from "@/components/record-sale/primitives"
import { categoryPath } from "@/lib/category-path"
import { invoicePdfUrl, type Catalog, type OrderDetail } from "@/lib/api"
import { formatJalali, formatJalaliDateTime } from "@/lib/jalali"
import { Money } from "@/components/common/money"
import { formatMoneyNumber } from "@/lib/money"
import { formatNumber } from "@/lib/persian-numbers"
import { cn } from "@/lib/utils"
import { D } from "../copy"
import {
  CAN_CANCEL,
  CAN_REFUND,
  FORWARD,
  cancelLoss,
  cogs,
  itemsDiscount,
  orderDiscountNote,
  itemsGross,
  marginPct,
  refundLoss,
  unitCount,
} from "../order-figures"
import { kitName } from "./dialogs"
import { WriteBtn } from "@/components/common/write-only"
import { useCanWrite } from "@/lib/use-session"

const TERMINAL_NOTE: Record<string, string> = {
  COMPLETED: D.terminalCompleted,
  CANCELLED: D.terminalCancelled,
  REFUNDED: D.terminalRefunded,
  VOIDED: D.terminalVoided,
}

function Row({ label, value, className }: { label: React.ReactNode; value: React.ReactNode; className?: string }) {
  return (
    <div className={cn("flex items-baseline justify-between gap-3 text-[13.5px] leading-[22px]", className)}>
      <span className="text-text-2">{label}</span>
      <span className="whitespace-nowrap tabular-nums">{value}</span>
    </div>
  )
}

/** A cost row: «−۱۹۹٬۲۷۳ تومان», or «۰ تومان». */
const neg = (n: number) => <Money value={-n} />
const sep = <div className="my-0.5 h-px w-full bg-border" />

export type Actions = {
  busy: boolean
  onForward: (status: string) => void
  onCancel: () => void
  onRefund: () => void
  /** «تغییر تاریخ پرداخت» (only offered for a paid order not yet in a settlement). */
  onChangePaidDate: () => void
  /** «باطل‌کردن سفارش»: offered for a committed PENDING / PAID / COMPLETED order. */
  canVoid: boolean
  /** Every reason the void-preview refuses it now (Persian), or null; both buttons are then disabled. */
  voidBlocked: string[] | null
  /** «ویرایش سفارش» (light edit): offered for every order that is not VOIDED. */
  canEdit: boolean
  onEdit: () => void
  /** «بازگشت به پرداخت‌شده»: a COMPLETED order goes back to PAID (the status only). */
  onBack: () => void
  onVoid: () => void
}

const PAID_STATUSES = new Set(["PAID", "COMPLETED"])

/** A paid order not yet in a settlement can still have its payment day moved. */
export const canChangePaidDate = (order: OrderDetail["order"]) =>
  PAID_STATUSES.has(order.status) && order.paid_date != null && order.settlement_id == null

// ── [1] header card ─────────────────────────────────────────────────────

export function HeaderCard({
  detail,
  catalog,
  timeZone,
  actions,
  mobile,
}: {
  detail: OrderDetail
  catalog: Catalog | null
  timeZone: string
  actions: Actions
  mobile: boolean
}) {
  const { order } = detail
  const waiting = order.awaiting_materials === 1
  // A waiting order cannot be completed (nothing has been sent): only PENDING -> PAID moves it (section 25).
  const canWrite = useCanWrite()
  const forward = !canWrite ? [] : waiting ? (order.status === "PENDING" ? ["PAID"] : []) : (FORWARD[order.status] ?? [])
  const kit = kitName(detail, catalog)
  const when = formatJalaliDateTime(order.order_date, timeZone)
  // An order that waited was made on an earlier moment than it is booked: show both.
  const madeOn = order.ordered_at && order.ordered_at !== order.order_date ? formatJalaliDateTime(order.ordered_at, timeZone) : null
  const print = (
    <a
      href={invoicePdfUrl(order.id)}
      className={btnClass("outline", "md", mobile ? "size-12 px-0" : undefined)}
      aria-label={mobile ? D.print : undefined}
    >
      <Printer className="size-4" />
      {!mobile && D.print}
    </a>
  )

  if (mobile) {
    const last = forward[forward.length - 1]
    return (
      <section className={cn(cardClass, "flex flex-col gap-2.5 p-3.5")}>
        <div className="flex flex-wrap gap-2">
          <StatusBadge status={order.status} />
          <ChannelBadge channel={order.channel} />
        </div>
        <div className="flex flex-col gap-0.5 text-[13px] text-text-3">
          <span>
            {D.customer}
            <b className="text-foreground"><ItemName>{order.customer_name || "—"}</ItemName></b>
          </span>
          <span className="tabular-nums">{D.registered(when)}</span>
          {madeOn && <span className="tabular-nums">{D.madeOn(madeOn)}</span>}
        </div>
        <div className="flex items-baseline justify-between text-[15px] font-bold">
          <span>{D.total}</span>
          <Money value={detail.customer_total} className="text-xl" unitClassName="text-xs" />
        </div>
        {forward.slice(0, -1).map((s) => (
          <WriteBtn key={s} className="h-12 w-full" disabled={actions.busy} onClick={() => actions.onForward(s)}>
            {D.mobileTransition(statusName(s))}
          </WriteBtn>
        ))}
        <div className={cn("grid gap-2", last ? "grid-cols-[1fr_48px]" : "grid-cols-1")}>
          {last ? (
            <WriteBtn variant="primary" className="h-12" disabled={actions.busy} onClick={() => actions.onForward(last)}>
              {D.mobileTransition(statusName(last))}
            </WriteBtn>
          ) : TERMINAL_NOTE[order.status] ? (
            <span className="flex items-center gap-1.5 text-[13px] text-text-3">
              <Info className="size-4 shrink-0" aria-hidden />
              {TERMINAL_NOTE[order.status]}
            </span>
          ) : null}
          {last ? print : null}
        </div>
        {!last && <div className="flex justify-end">{print}</div>}
        <EditButton actions={actions} mobile />
        <BackToPaidButton order={order} actions={actions} mobile />
      </section>
    )
  }

  return (
    <section className={cn(cardClass, "flex flex-col gap-4 px-5 py-[18px]")}>
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <span dir="ltr" className="font-mono text-xl font-semibold text-heading">
              {order.invoice_number}
            </span>
            <StatusBadge status={order.status} />
            <ChannelBadge channel={order.channel} />
          </div>
          <div className="flex flex-wrap gap-x-3.5 gap-y-1 text-[13px] text-text-3">
            <span>
              {D.customer}
              <b className="text-foreground"><ItemName>{order.customer_name || "—"}</ItemName></b>
            </span>
            <span className="tabular-nums">{D.registered(when)}</span>
            {madeOn && <span className="tabular-nums">{D.madeOn(madeOn)}</span>}
            <span>{kit ? D.packaging(kit) : D.noPackaging}</span>
          </div>
        </div>
        <div className="flex shrink-0 flex-col items-end">
          <span className="text-xs text-text-3">{D.total}</span>
          <Money value={detail.customer_total} className="text-[22px] font-bold" unitClassName="text-xs" />
        </div>
      </div>
      <div className="h-px w-full bg-border" />
      <div className="flex flex-wrap items-center gap-2">
        {forward.length > 0 ? (
          <>
            <span className="me-1 text-xs font-bold text-text-3">{D.transitionsLabel}</span>
            {forward.map((s, i) => (
              <WriteBtn
                key={s}
                variant={i === forward.length - 1 ? "primary" : "outline"}
                disabled={actions.busy}
                onClick={() => actions.onForward(s)}
              >
                {statusName(s)}
              </WriteBtn>
            ))}
          </>
        ) : TERMINAL_NOTE[order.status] ? (
          <span className="flex items-center gap-1.5 text-[13px] text-text-3">
            <Info className="size-4" aria-hidden />
            {TERMINAL_NOTE[order.status]}
          </span>
        ) : null}
        {print}
        <EditButton actions={actions} />
        <BackToPaidButton order={order} actions={actions} />
        <span className="grow" />
        {CAN_CANCEL.has(order.status) && (
          <WriteBtn
            className="border-loss-border text-loss hover:bg-loss-soft"
            disabled={actions.busy}
            onClick={actions.onCancel}
          >
            <Ban className="size-4" />
            {D.cancelOrder}
          </WriteBtn>
        )}
        {CAN_REFUND.has(order.status) && !waiting && (
          <WriteBtn
            className="border-loss-border text-loss hover:bg-loss-soft"
            disabled={actions.busy}
            onClick={actions.onRefund}
          >
            <Undo2 className="size-4 -scale-x-100" />
            {D.refundOrder}
          </WriteBtn>
        )}
        {actions.canVoid && <VoidButtons actions={actions} />}
      </div>
      {canWrite && actions.canVoid && actions.voidBlocked && <VoidBlockedNote texts={actions.voidBlocked} />}
    </section>
  )
}

/** «باطل‌کردن سفارش»: a sale entered by mistake (accounting-rules section 20); a wrong line or quantity is edited in place. */
function VoidButtons({ actions, mobile = false }: { actions: Actions; mobile?: boolean }) {
  const disabled = actions.busy || actions.voidBlocked != null
  return (
    <>
      <WriteBtn
        size={mobile ? "lg" : "md"}
        className={cn("border-loss-border text-loss hover:bg-loss-soft", mobile && "w-full")}
        disabled={disabled}
        onClick={actions.onVoid}
      >
        <Eraser className="size-4" />
        {D.voidOrder}
      </WriteBtn>
    </>
  )
}

function VoidBlockedNote({ texts }: { texts: string[] }) {
  return (
    <div className="flex flex-col gap-1">
      {texts.map((text) => (
        <p key={text} className="flex items-start gap-1.5 text-[12.5px] leading-5 text-text-3">
          <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          <span>{text}</span>
        </p>
      ))}
    </div>
  )
}

/** «ویرایش سفارش»: the light edit (date, payment, shipping, postage, customer, notes). */
function EditButton({ actions, mobile = false }: { actions: Actions; mobile?: boolean }) {
  if (!actions.canEdit) return null
  return (
    <WriteBtn size={mobile ? "lg" : "md"} className={mobile ? "h-12 w-full" : undefined} disabled={actions.busy} onClick={actions.onEdit}>
      <SquarePen className="size-4" />
      {D.editOrder}
    </WriteBtn>
  )
}

/** «بازگشت به پرداخت‌شده»: only for a COMPLETED order (marked completed but not sent). */
function BackToPaidButton({ order, actions, mobile = false }: { order: OrderDetail["order"]; actions: Actions; mobile?: boolean }) {
  if (order.status !== "COMPLETED") return null
  return (
    <WriteBtn size={mobile ? "lg" : "md"} className={mobile ? "h-12 w-full" : undefined} disabled={actions.busy} onClick={actions.onBack}>
      <Undo2 className="size-4 -scale-x-100" />
      {D.backToPaid}
    </WriteBtn>
  )
}

/**
 * A voided order (when, why, its replacement) and a correction (the order it replaces): both sides of
 * the link, so either detail screen leads to the other.
 */
export function CorrectionBanner({ detail, timeZone }: { detail: OrderDetail; timeZone: string }) {
  const { order } = detail
  if (order.status === "VOIDED") {
    return (
      <section role="status" className={cn(cardClass, "flex flex-col gap-1.5 border-border-strong bg-surface-2 px-5 py-4")}>
        <div className="flex items-center gap-2 text-[14px] font-bold text-heading">
          <Eraser className="size-4 text-text-3" aria-hidden />
          {D.voidedTitle}
        </div>
        <div className="flex flex-wrap gap-x-3.5 gap-y-1 text-[13px] text-text-2">
          {order.voided_at && <span className="tabular-nums">{D.voidedWhen(formatJalaliDateTime(order.voided_at, timeZone))}</span>}
          {order.void_reason && <span dir="auto">{D.voidedReason(order.void_reason)}</span>}
        </div>
        <p className="text-[12.5px] text-text-3">{D.voidedNote}</p>
        {order.replaced_by_order_id != null && (
          <p className="text-[13px]">
            {D.replacedByLead}{" "}
            <Link href={`/orders/view/?id=${order.replaced_by_order_id}`} className="font-semibold text-heading underline">
              <span dir="ltr">{order.replaced_by_invoice_number ?? ""}</span>
            </Link>
          </p>
        )}
      </section>
    )
  }
  if (order.replaces_order_id != null) {
    return (
      <section role="status" className={cn(cardClass, "flex flex-wrap items-center gap-1.5 px-5 py-3 text-[13px]")}>
        <PencilLine className="size-4 text-text-3" aria-hidden />
        <span>{D.replacesLead}</span>
        <Link href={`/orders/view/?id=${order.replaces_order_id}`} className="font-semibold text-heading underline">
          <span dir="ltr">{order.replaces_invoice_number ?? ""}</span>
        </Link>
        <span className="text-text-3">{D.replacesVoided}</span>
      </section>
    )
  }
  return null
}

/** Mobile «عملیات حساس»: the destructive pair in its own section. */
export function SensitiveActions({ detail, actions }: { detail: OrderDetail; actions: Actions }) {
  const s = detail.order.status
  const canWrite = useCanWrite()
  const refundable = CAN_REFUND.has(s) && detail.order.awaiting_materials !== 1
  if (!canWrite || (!CAN_CANCEL.has(s) && !refundable && !actions.canVoid)) return null
  return (
    <section className="flex flex-col gap-2 border-t border-dashed border-border-strong pt-3.5">
      <h2 className="text-xs font-bold text-text-3">{D.sensitive}</h2>
      {CAN_CANCEL.has(s) && (
        <WriteBtn
          size="lg"
          className="w-full border-loss-border text-loss hover:bg-loss-soft"
          disabled={actions.busy}
          onClick={actions.onCancel}
        >
          <Ban className="size-4" />
          {D.cancelOrder}
        </WriteBtn>
      )}
      {refundable && (
        <WriteBtn
          size="lg"
          className="w-full border-loss-border text-loss hover:bg-loss-soft"
          disabled={actions.busy}
          onClick={actions.onRefund}
        >
          <Undo2 className="size-4 -scale-x-100" />
          {D.refundOrder}
        </WriteBtn>
      )}
      {actions.canVoid && <VoidButtons actions={actions} mobile />}
      {actions.canVoid && actions.voidBlocked && <VoidBlockedNote texts={actions.voidBlocked} />}
    </section>
  )
}

// ── [2] items + customer total ─────────────────────────────────────────

/** The unit now shows on mobile too (rule 11), so the block no longer differs by layout. */
function CustomerBlock({ detail }: { detail: OrderDetail }) {
  const discount = itemsDiscount(detail)
  const orderDiscount = detail.order.order_discount
  const note = orderDiscount ? orderDiscountNote(orderDiscount) : ""
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center gap-1.5 text-xs font-bold text-text-3">
        <CircleUserRound className="size-3.5" aria-hidden />
        {D.customerBlock}
      </div>
      <Row label={D.itemsGross} value={<Money value={itemsGross(detail)} />} />
      <Row label={D.discount} value={neg(discount)} />
      {orderDiscount && (
        <>
          <Row label={D.orderDiscount} value={neg(orderDiscount.amount)} />
          {note && <ItemName className="text-xs text-text-3">{note}</ItemName>}
        </>
      )}
      <Row label={D.shipping} value={<Money value={detail.order.shipping_charge} />} />
      {sep}
      <div className="flex items-baseline justify-between gap-3 text-[15px] font-bold">
        <span>{D.total}</span>
        <Money value={detail.customer_total} className="text-xl" unitClassName="text-xs" />
      </div>
    </div>
  )
}

export function ItemsCard({
  detail,
  catalog,
  mobile,
}: {
  detail: OrderDetail
  catalog: Catalog | null
  mobile: boolean
}) {
  const categories = new Map((catalog?.products ?? []).map((p) => [p.id, categoryPath(p)]))
  const caption = D.itemsCaption(detail.items.length, unitCount(detail))

  if (mobile) {
    return (
      <section className={cn(cardClass, "overflow-hidden")} aria-labelledby="it">
        <div className="flex justify-between px-3.5 pt-3.5 pb-2">
          <h2 id="it" className="text-sm font-bold text-heading">
            {D.itemsCard}
          </h2>
          <span className="text-xs text-text-3">{caption}</span>
        </div>
        {detail.items.map((i) => (
          <div key={i.id} className="flex items-start justify-between gap-3 border-t border-border px-3.5 py-2.5">
            <div className="flex min-w-0 flex-col">
              <ItemName className="font-bold">{i.product_name}</ItemName>
              <span className="text-xs text-text-3 tabular-nums">
                {D.mobileQty(i.quantity, i.list_unit_price)}
                {i.discount_amount > 0 && ` · ${D.mobileDiscount(i.discount_amount, i.discount_reason)}`}
              </span>
            </div>
            <b>
              <Money value={i.list_price - i.discount_amount} />
            </b>
          </div>
        ))}
        <div className="border-t border-border px-3.5 py-3">
          <CustomerBlock detail={detail} />
        </div>
      </section>
    )
  }

  return (
    <section className={cn(cardClass, "overflow-hidden")} aria-labelledby="it">
      <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-4">
        <h2 id="it" className="text-base font-bold text-heading">
          {D.itemsCard}
        </h2>
        <span className="text-xs text-text-3">{caption}</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-0 text-[13.5px]">
          <thead>
            <tr className="text-xs font-semibold text-text-3 [&>th]:h-10 [&>th]:border-b [&>th]:border-border [&>th]:bg-surface-2 [&>th]:px-4 [&>th]:text-start [&>th]:whitespace-nowrap">
              <th scope="col" className="w-full">
                {D.colProduct}
              </th>
              <th scope="col">{D.colQty}</th>
              <th scope="col">{D.colUnitPrice}</th>
              <th scope="col">{D.colDiscount}</th>
              <th scope="col">{D.colLineTotal}</th>
            </tr>
          </thead>
          <tbody>
            {detail.items.map((i) => {
              const sub = [categories.get(i.product_id), i.discount_reason ? D.discountReason(i.discount_reason) : null]
                .filter(Boolean)
                .join(" · ")
              return (
                <tr
                  key={i.id}
                  className="hover:[&>td]:bg-surface-2 [&>td]:h-[52px] [&>td]:border-b [&>td]:border-border [&>td]:px-4 [&>td]:whitespace-nowrap last:[&>td]:border-b-0"
                >
                  <td>
                    <div className="flex flex-col leading-[1.4]">
                      <ItemName className="font-bold">{i.product_name}</ItemName>
                      {sub && <ItemName className="text-xs text-text-3">{sub}</ItemName>}
                    </div>
                  </td>
                  <td className="tabular-nums">{formatNumber(i.quantity)}</td>
                  <td>
                    <Money value={i.list_unit_price} />
                  </td>
                  <td className={cn(!i.discount_amount && "text-text-3")}>
                    {i.discount_amount ? <Money value={-i.discount_amount} /> : "—"}
                  </td>
                  <td className="font-bold">
                    <Money value={i.list_price - i.discount_amount} />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className="flex justify-end border-t border-border px-5 py-3.5">
        <div className="w-[340px] max-w-full">
          <CustomerBlock detail={detail} />
        </div>
      </div>
    </section>
  )
}

// ── [3] internal cost and profit (never on the invoice) ────────────────

/** `value` is integer Rial, or null for «—». */
function ProfitBand({ label, value, tone }: { label: string; value: number | null; tone: "pos" | "neg" | "nil" }) {
  return (
    <div
      className={cn(
        "-mx-2.5 flex items-baseline justify-between gap-3 rounded-lg px-2.5 py-2 text-[15px] font-bold",
        tone === "pos" && "bg-profit-soft text-profit",
        tone === "neg" && "bg-loss-soft text-loss",
        tone === "nil" && "bg-surface-3 text-text-3"
      )}
    >
      <span>{label}</span>
      <span className="text-xl whitespace-nowrap">
        {value == null ? "—" : <Money value={value} unitClassName="text-xs text-current" />}
      </span>
    </div>
  )
}

/**
 * Payment and settlement facts (internal only, never on the invoice): the
 * method, the reference, the payment day, the STORED expected settlement
 * date (not recomputed here) and whether a settlement holds the order.
 */
function PaymentBlock({ detail, actions }: { detail: OrderDetail; actions: Actions | null }) {
  const { order } = detail
  const paid = PAID_STATUSES.has(order.status)
  const settleText =
    order.settlement_id != null ? D.settled(order.settlement_id) : paid ? D.unsettled : D.notPaidYet
  return (
    <div className="flex flex-col gap-1.5">
      <div className="text-xs font-bold text-text-3">{D.payBlock}</div>
      <Row label={D.payMethod} value={<ItemName truncate className="max-w-[220px]">{order.payment_method_name ?? D.payNone}</ItemName>} />
      {order.payment_reference && (
        <Row
          label={D.payRef}
          value={
            <span dir="auto" className="min-w-0">
              <ItemName truncate className="max-w-[220px]">{order.payment_reference}</ItemName>
            </span>
          }
        />
      )}
      <Row
        label={D.paidDate}
        value={<span className="tabular-nums">{order.paid_date ? formatJalali(order.paid_date) : "—"}</span>}
      />
      {order.payment_method_id != null && (
        <>
          <Row
            label={D.expectedDate}
            value={
              <span className="tabular-nums">
                {order.expected_settlement_date ? formatJalali(order.expected_settlement_date) : "—"}
              </span>
            }
          />
          <Row
            label={D.settleState}
            value={
              <span className={cn(order.settlement_id != null ? "text-profit" : paid ? "text-warn" : "text-text-3")}>
                {settleText}
              </span>
            }
          />
        </>
      )}
      {actions && canChangePaidDate(order) && (
        <div className="flex justify-end">
          <WriteBtn size="sm" variant="ghost" disabled={actions.busy} onClick={actions.onChangePaidDate}>
            {D.changePaidDate}
          </WriteBtn>
        </div>
      )}
    </div>
  )
}

export function InternalCard({
  detail,
  catalog,
  mobile,
  actions = null,
}: {
  detail: OrderDetail
  catalog: Catalog | null
  mobile: boolean
  actions?: Actions | null
}) {
  const { order } = detail
  const status = order.status
  const kit = kitName(detail, catalog) ?? D.noPackaging
  const window = catalog?.settings.postage_estimate_window ?? 3
  const draft = status === "DRAFT"
  const cancelled = status === "CANCELLED"
  const refunded = status === "REFUNDED"
  const voided = status === "VOIDED"

  // A draft froze nothing; a cancelled order's packaging came back and it
  // was never posted — neither has real costs to show (only the fee). A
  // voided order was never a sale: no cost, and not even the fee is a loss.
  const noCosts = draft || cancelled || voided
  const costRows = (
    <>
      {!mobile && <Row label={D.revenue} value={<Money value={detail.customer_total} />} />}
      <Row label={D.cogs} value={noCosts ? "—" : neg(cogs(detail))} />
      <Row label={D.packagingRow(kit)} value={noCosts ? "—" : neg(order.packaging_cost)} />
      <Row
        label={
          <span className="flex flex-col leading-[1.35]">
            <span>
              {mobile ? D.postageMobile : D.postage}
              {!mobile && (
                <span className="ms-1 inline-flex h-[18px] items-center rounded-md bg-surface-2 px-1.5 text-[10.5px]">
                  {D.estimatedChip}
                </span>
              )}
            </span>
            <span className="text-[11px] text-text-3">{mobile ? D.postageHintShort : D.postageHint(window)}</span>
          </span>
        }
        value={noCosts ? "—" : neg(order.postage_cost)}
      />
      <Row label={D.fee} value={voided ? "—" : neg(order.transaction_fee)} />
    </>
  )

  let bottom: React.ReactNode
  if (voided) {
    bottom = (
      <>
        <ProfitBand label={mobile ? D.profitMobile : D.profit} value={null} tone="nil" />
        <Note>{D.voidedNote}</Note>
      </>
    )
  } else if (draft) {
    bottom = (
      <>
        <ProfitBand label={mobile ? D.profitMobile : D.profit} value={null} tone="nil" />
        <Note>{D.draftNote}</Note>
      </>
    )
  } else if (cancelled) {
    const loss = cancelLoss(order)
    bottom = (
      <>
        <ProfitBand label={mobile ? D.profitMobile : D.profit} value={null} tone="nil" />
        <Note>{D.cancelledNote}</Note>
        {loss > 0 && <Row label={D.cancelLoss} value={<Money value={-loss} unitClassName="text-current" />} className="font-bold text-loss" />}
      </>
    )
  } else if (refunded) {
    const loss = refundLoss(order)
    bottom = (
      <>
        <div className="flex flex-col">
          <Row
            label={D.refundOriginal}
            value={<Money value={detail.profit ?? 0} unitClassName="text-current" />}
            className={cn("font-bold", (detail.profit ?? 0) < 0 ? "text-loss" : "text-profit")}
          />
          <span className="text-[11px] text-text-3">{D.refundOriginalNote}</span>
        </div>
        <ProfitBand label={D.refundLoss} value={-loss} tone="neg" />
        <span className="text-xs text-text-3 tabular-nums">
          {D.refundLossBreakdown(order.packaging_cost, order.postage_cost, order.transaction_fee)}
        </span>
      </>
    )
  } else if (detail.profit == null) {
    // An order waiting for materials has no frozen cost yet, so no profit (accounting-rules section 25).
    bottom = <span className="text-xs text-text-2">{D.awaitingProfitNote}</span> // NEW
  } else {
    const profit = detail.profit
    const margin = marginPct(profit, detail.customer_total)
    const shipCost = order.packaging_cost + order.postage_cost
    const shipResult = order.shipping_charge - shipCost
    bottom = (
      <>
        <ProfitBand
          label={mobile ? D.profitMobile : profit < 0 ? D.loss : D.profit}
          value={profit}
          tone={profit < 0 ? "neg" : "pos"}
        />
        {!mobile && (
          <Row
            label={<span className="text-xs text-text-3">{D.margin}</span>}
            value={<span className="text-xs text-text-3">{margin == null ? "—" : `${formatNumber(margin)}٪`}</span>}
          />
        )}
        {!mobile && (order.shipping_charge > 0 || order.postage_cost > 0) && (
          <div className="rounded-lg border border-border bg-card px-2.5 py-2 text-xs text-text-2 tabular-nums">
            {D.shipEcon(formatMoneyNumber(order.shipping_charge), formatMoneyNumber(shipCost))}{" "}
            <b className={shipResult < 0 ? "text-loss" : "text-profit"}>
              <Money value={shipResult} unitClassName="text-current" />
            </b>
          </div>
        )}
      </>
    )
  }

  return (
    <section className={cn(cardClass, "bg-surface-2")} aria-labelledby="ic">
      <div
        className={cn(
          "flex items-center justify-between gap-3 border-b border-dashed border-border",
          mobile ? "px-3.5 py-3" : "px-5 py-4"
        )}
      >
        <h2 id="ic" className={cn("flex items-center gap-2 font-bold text-heading", mobile ? "text-sm" : "text-base")}>
          <Lock className="size-4" aria-hidden />
          {D.internalCard}
        </h2>
        <span className="text-xs text-text-3">{D.internalCaption}</span>
      </div>
      <div className={cn("flex flex-col gap-2", mobile ? "p-3.5" : "p-5")}>
        {costRows}
        {sep}
        {bottom}
        {sep}
        <PaymentBlock detail={detail} actions={actions} />
      </div>
    </section>
  )
}

function Note({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex gap-1.5 text-xs leading-[19px] text-text-3">
      <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
      <span>{children}</span>
    </p>
  )
}
