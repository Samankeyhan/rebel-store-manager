"use client"

import * as React from "react"
import { PreviewError } from "@/components/common/preview-error"
import {
  Ban,
  Box,
  ChartColumn,
  Eraser,
  History,
  Info,
  Package,
  PackageCheck,
  Percent,
  Truck,
  Undo2,
  Wallet,
  CalendarCheck,
} from "lucide-react"
import { ClosedPeriodNotice } from "@/components/common/closed-day-warning"
import { DateField } from "@/components/common/date-field"
import { InlineMessage, Label, Help } from "@/components/record-sale/primitives"
import { statusName } from "@/components/common/status"
import { cn } from "@/lib/utils"
import { getReturnPreview, type Catalog, type OrderDetail, type ReturnPreview, type VoidPreview } from "@/lib/api"
import { formatJalali, utcToLocal } from "@/lib/jalali"
import { blockerRefusal } from "@/lib/order-correction"
import { formatNumber, formatQuantity } from "@/lib/persian-numbers"
import { formatMoney } from "@/lib/money"
import { D } from "../copy"
import { refundLoss } from "../order-figures"
import { ConfirmShell, Effect, Irreversible } from "./confirm-shell"

const MirroredTruck = ({ className }: { className?: string }) => (
  <Truck className={cn(className, "-scale-x-100")} />
)
const MirroredUndo = ({ className }: { className?: string }) => (
  <Undo2 className={cn(className, "-scale-x-100")} />
)

/** «۱ «A»، ۲ «B» و ۳ «C»» */
function joinLines(parts: string[]): string {
  if (parts.length <= 1) return parts.join("")
  return `${parts.slice(0, -1).join("، ")} و ${parts[parts.length - 1]}`
}

export function kitName(detail: OrderDetail, catalog: Catalog | null): string | null {
  const id = detail.order.packaging_kit_id
  if (id == null) return null
  return catalog?.kits.find((k) => k.id === id)?.name ?? D.unknownKit
}

function ReasonField({
  id,
  label,
  placeholder,
  optional,
  help = D.reasonHelp,
  value,
  onChange,
  mobile,
}: {
  id: string
  label: string
  placeholder: string
  optional?: boolean
  help?: string
  value: string
  onChange: (v: string) => void
  mobile: boolean
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-[13px] font-semibold">
        {label} {optional && <span className="font-normal text-text-3">{D.optional}</span>}
      </label>
      <input
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className={cn(
          "w-full rounded-lg border border-border-strong bg-card px-3 text-sm outline-none placeholder:text-text-3 focus:border-heading focus:ring-3 focus:ring-ring/30",
          mobile ? "h-11" : "h-10"
        )}
      />
      <span className="text-xs text-text-3">{help}</span>
    </div>
  )
}

type DialogProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  detail: OrderDetail
  catalog: Catalog | null
  timeZone: string
  mobile: boolean
  busy: boolean
}

/** Units of a material for a line («۰٫۵ لیتر»); "piece" is shown as «عدد», as everywhere. */
function unitText(unit: string): string {
  return unit === "piece" ? "عدد" : unit
}

type BackProduct = { name: string; quantity: number }
type BackMaterial = { name: string; unit: string; reasons: Record<string, number> }

/**
 * What a cancel, a void and a correction put back to stock, as the preview of the order's open lots lists it:
 * the finished products, the materials made at the sale (what a made-to-order line took when it was sold) and
 * the packaging materials, each with its quantity. Nothing is guessed from the catalog.
 */
export function StockBackEffects({ products, materials }: { products: BackProduct[]; materials: BackMaterial[] }) {
  const made = materials.filter((m) => m.reasons.PRODUCTION_CONSUMPTION != null)
  const pack = materials.filter((m) => m.reasons.PACKAGING != null)
  const line = (m: BackMaterial, reason: string) => `${formatQuantity(m.reasons[reason])} ${unitText(m.unit)} «${m.name}»`
  return (
    <>
      {products.length > 0 && (
        <Effect tone="up" icon={Package} lead={D.voidProductsLead}>
          {joinLines(products.map((p) => `${formatNumber(p.quantity)} «${p.name}»`))}.
        </Effect>
      )}
      {made.length > 0 && (
        <Effect tone="up" icon={Box} lead={D.stockMadeLead}>
          {joinLines(made.map((m) => line(m, "PRODUCTION_CONSUMPTION")))}.
        </Effect>
      )}
      {pack.length > 0 && (
        <Effect tone="up" icon={Box} lead={D.stockPackLead}>
          {joinLines(pack.map((m) => line(m, "PACKAGING")))}.
        </Effect>
      )}
      {products.length === 0 && materials.length === 0 && (
        <Effect tone="flat" icon={Package}>
          {D.voidNothingBack}
        </Effect>
      )}
    </>
  )
}

export type ReturnLoad = { status: "loading" } | { status: "error"; error: unknown; retry: () => void } | { status: "ready"; preview: ReturnPreview }

/** The return-preview of an order while its dialog is open (read again each time it opens). */
function useReturnPreview(orderId: number, target: "CANCELLED" | "REFUNDED", open: boolean): ReturnLoad {
  const [loaded, setLoaded] = React.useState<{ key: string; load: ReturnLoad } | null>(null)
  const [attempt, setAttempt] = React.useState(0)
  const key = open ? `${orderId}|${target}|${attempt}` : null
  React.useEffect(() => {
    if (key == null) return
    let cancelled = false
    getReturnPreview(orderId, target).then(
      (preview) => !cancelled && setLoaded({ key, load: { status: "ready", preview } }),
      (error: unknown) =>
        !cancelled && setLoaded({ key, load: { status: "error", error, retry: () => setAttempt((a) => a + 1) } })
    )
    return () => {
      cancelled = true
      setLoaded(null)
    }
  }, [key, orderId, target])
  return key != null && loaded?.key === key ? loaded.load : { status: "loading" }
}

/** The blockers of a return-preview, in Persian; empty when it may be done. */
function returnBlockerTexts(preview: ReturnPreview): string[] {
  return preview.blockers.map((b) => {
    const refusal = blockerRefusal(b)
    return refusal ? D.voidRefusal(refusal) : b.code
  })
}

/** Loading, failure and refusal rows of a return-preview; null when it is ready and nothing refuses it. */
function ReturnState({ load }: { load: ReturnLoad }) {
  if (load.status === "loading") return <p className="text-[13px] text-text-3">{D.returnLoading}</p>
  if (load.status === "error") return <PreviewError error={load.error} fallback={D.returnPreviewFailed} onRetry={load.retry} />
  return (
    <>
      {returnBlockerTexts(load.preview).map((text) => (
        <InlineMessage key={text} severity="error">
          {text}
        </InlineMessage>
      ))}
    </>
  )
}

/**
 * Cancel: only from DRAFT/PENDING/PAID (never shipped). Restores products
 * and packaging if stock was committed; postage is not a cost; the fee is
 * the only loss. A DRAFT committed nothing, so nothing returns and nothing
 * is lost.
 */
export function CancelDialog({
  onConfirm,
  ...p
}: DialogProps & { onConfirm: (reason: string | null) => void }) {
  const { order } = p.detail
  const committed = !!order.stock_committed
  // Waiting for materials (accounting-rules section 25): paid or pending, nothing taken from stock, in no report.
  const waiting = order.awaiting_materials === 1
  const [reason, setReason] = React.useState("")
  // A draft took nothing out of stock: nothing to read. Else what the cancel puts back, from the order's open lots; a paid
  // order waiting for materials reads it for the closed-day warning only (its fee becomes a loss today).
  const load = useReturnPreview(order.id, "CANCELLED", p.open && (committed || (waiting && order.paid_date != null)))
  const refused = load.status === "ready" && load.preview.blockers.length > 0
  const localDay = utcToLocal(order.order_date, p.timeZone)
  const month = localDay ? formatJalali(localDay.iso, "MMMM") : ""
  const inv = order.invoice_number ?? ""

  return (
    <ConfirmShell
      open={p.open}
      onOpenChange={(o) => {
        if (!o) setReason("")
        p.onOpenChange(o)
      }}
      mobile={p.mobile}
      busy={p.busy}
      icon={Ban}
      title={D.cancelTitle(inv)}
      subtitle={
        committed
          ? D.cancelSubtitle(statusName(order.status))
          : waiting
            ? D.cancelSubtitleAwaiting(statusName(order.status))
            : D.cancelSubtitleDraft(statusName(order.status))
      }
      confirmLabel={D.cancelOrder}
      confirmIcon={Ban}
      confirmDisabled={committed && (load.status !== "ready" || refused)}
      onConfirm={() => onConfirm(committed && reason.trim() ? reason.trim() : null)}
    >
      <WhichAction>{D.cancelWrongEntry}</WhichAction>
      {load.status === "ready" && <ClosedPeriodNotice closing={load.preview.closing} />}
      {committed ? (
        <>
          {load.status === "ready" && !refused ? (
            <StockBackEffects products={load.preview.products} materials={load.preview.materials} />
          ) : (
            <ReturnState load={load} />
          )}
          <Effect tone="flat" icon={MirroredTruck} lead={D.effNoPostageLead}>
            {D.effNoPostageBody}
          </Effect>
          {order.transaction_fee > 0 ? (
            <Effect tone="down" icon={Percent} lead={D.effFeeLead}>
              <span className="tabular-nums">{formatMoney(order.transaction_fee)}</span> {D.effFeeBody}
            </Effect>
          ) : (
            <Effect tone="flat" icon={Percent} lead={D.effNoLossLead}>
              {D.effNoLossBody}
            </Effect>
          )}
        </>
      ) : waiting ? (
        <>
          <Effect tone="flat" icon={Package} lead={D.effAwaitingStockLead}>
            {D.effAwaitingStockBody}
          </Effect>
          {order.paid_date != null && order.transaction_fee > 0 ? (
            <Effect tone="down" icon={Percent} lead={D.effFeeLead}>
              <span className="tabular-nums">{D.effAwaitingFee(order.transaction_fee)}</span>
            </Effect>
          ) : (
            <Effect tone="flat" icon={Percent} lead={D.effNoLossLead}>
              {D.effNoLossBody}
            </Effect>
          )}
        </>
      ) : (
        <Effect tone="flat" icon={Package}>
          {D.effDraftNothing}
        </Effect>
      )}
      {order.status === "PAID" && (
        <Effect tone="flat" icon={Wallet} lead={D.effMoneyLead}>
          <span className="tabular-nums">{formatMoney(p.detail.customer_total)}</span> {D.effMoneyBody}
        </Effect>
      )}
      <Effect tone="flat" icon={ChartColumn} lead={D.effReportsLead}>
        {committed ? D.effReportsBody(month) : waiting ? D.effAwaitingReports : D.effReportsDraft}
      </Effect>
      {/* The reason is stored only alongside restored stock: a draft has none,
          so the field would silently go nowhere. */}
      {committed && (
        <ReasonField
          id="cancel-reason"
          label={D.cancelReasonLabel}
          placeholder={D.cancelReasonPlaceholder}
          value={reason}
          onChange={setReason}
          mobile={p.mobile}
        />
      )}
      <Irreversible />
    </ConfirmShell>
  )
}

/**
 * Refund: only from PAID/COMPLETED (always committed). Products come back
 * (made-to-order units as finished stock); packaging was used up; packaging
 * + postage + fee become the loss. No amount is captured.
 */
export function RefundDialog({
  onConfirm,
  ...p
}: DialogProps & { onConfirm: (reason: string | null) => void }) {
  const { order } = p.detail
  const [reason, setReason] = React.useState("")
  const load = useReturnPreview(order.id, "REFUNDED", p.open)
  const refused = load.status === "ready" && load.preview.blockers.length > 0
  const loss = refundLoss(order)
  const inv = order.invoice_number ?? ""

  return (
    <ConfirmShell
      open={p.open}
      onOpenChange={(o) => {
        if (!o) setReason("")
        p.onOpenChange(o)
      }}
      mobile={p.mobile}
      busy={p.busy}
      icon={MirroredUndo}
      title={D.refundTitle(inv)}
      subtitle={D.refundSubtitle}
      confirmLabel={D.refundOrder}
      confirmIcon={MirroredUndo}
      confirmDisabled={load.status !== "ready" || refused}
      onConfirm={() => onConfirm(reason.trim() || null)}
      width={580}
    >
      {load.status === "ready" && <ClosedPeriodNotice closing={load.preview.closing} />}
      {load.status === "ready" && !refused ? (
        <Effect tone="up" icon={PackageCheck} lead={D.effOnlyProductsLead}>
          {joinLines(load.preview.products.map((i) => `${formatNumber(i.quantity)} «${i.name}»`))}.
        </Effect>
      ) : (
        <ReturnState load={load} />
      )}
      <Effect tone="down" icon={Box} lead={D.effLossLead}>
        <span className="tabular-nums">
          {D.effLossBody(order.packaging_cost, order.postage_cost, order.transaction_fee, loss)}
        </span>
        {order.packaging_kit_id != null && <> {D.effBoxNotReturned}</>}
      </Effect>
      <Effect tone="flat" icon={Wallet} lead={D.effRefundMoneyLead}>
        {D.effRefundMoneyBody}
      </Effect>
      {/* Both figures, kept apart as the P&L keeps gross profit and refund losses. */}
      <div className="grid grid-cols-2 gap-2.5 rounded-[10px] bg-surface-2 p-3">
        <div className="flex flex-col">
          <span className="text-xs text-text-3">{D.refundOriginal}</span>
          <span
            className={cn(
              "font-bold tabular-nums",
              (p.detail.profit ?? 0) < 0 ? "text-loss" : "text-profit"
            )}
          >
            {formatMoney(p.detail.profit ?? 0)}
          </span>
        </div>
        <div className="flex flex-col">
          <span className="text-xs text-text-3">{D.refundLoss}</span>
          <span className="font-bold text-loss tabular-nums">{formatMoney(-loss)}</span>
        </div>
      </div>
      <ReasonField
        id="refund-reason"
        label={D.refundReasonLabel}
        placeholder={D.refundReasonPlaceholder}
        optional
        value={reason}
        onChange={setReason}
        mobile={p.mobile}
      />
      <Irreversible />
    </ConfirmShell>
  )
}

/** The first line of the cancel and void dialogs: which of the two the owner wants. */
function WhichAction({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex items-start gap-2 rounded-lg border border-border bg-card px-3 py-2.5 text-[13px] leading-[21px] font-semibold text-heading">
      <Info className="mt-0.5 size-4 shrink-0 text-text-3" aria-hidden />
      <span>{children}</span>
    </p>
  )
}

export type PreviewLoad = { status: "loading" } | { status: "error"; error: unknown; retry: () => void } | { status: "ready"; preview: VoidPreview }

/** The effect rows of a void, all from the void-preview (what the server will do), nothing computed here. */
export function VoidEffects({ preview }: { preview: VoidPreview }) {
  const month = formatJalali(preview.order_day, "MMMM yyyy")
  // A product's cost is always of one unit; a material's says of how many (`cost_per`).
  const costChanges = [...preview.products.map((p) => ({ ...p, cost_per: 1 })), ...preview.materials].filter(
    (i) => i.unit_cost_before != null && i.unit_cost_after != null && i.unit_cost_after !== i.unit_cost_before
  )
  const legacy = [...preview.products, ...preview.materials].filter((i) => i.frozen_cost_known === 0)
  return (
    <>
      <StockBackEffects products={preview.products} materials={preview.materials} />
      {costChanges.length > 0 && (
        <Effect tone="flat" icon={History} lead={D.voidCostLead}>
          <span className="tabular-nums">
            {joinLines(costChanges.map((i) => D.voidCost(i.name, i.unit_cost_before as number, i.unit_cost_after as number, i.cost_per)))}.
          </span>
        </Effect>
      )}
      {legacy.length > 0 && (
        <Effect tone="flat" icon={History} lead={D.voidLegacyLead}>
          {D.voidLegacyCost(joinLines(legacy.map((i) => `«${i.name}»`)))}
        </Effect>
      )}
      <Effect tone="flat" icon={ChartColumn} lead={D.effReportsLead}>
        <span className="tabular-nums">
          {preview.profit == null ? D.voidAwaitingReports : D.voidReportsBody(month, preview.customer_total, preview.profit)}
        </span>
      </Effect>
      {preview.transaction_fee > 0 && (
        <Effect tone="flat" icon={Percent} lead={D.voidFeeLead}>
          <span className="tabular-nums">{D.voidFeeBody(preview.transaction_fee)}</span>
        </Effect>
      )}
      {preview.pending_settlement === 1 && (
        <Effect tone="flat" icon={Wallet} lead={D.voidPendingLead}>
          {D.voidPendingBody}
        </Effect>
      )}
      <Effect tone="flat" icon={Eraser} lead={D.voidKeptLead}>
        {D.voidKeptBody}
      </Effect>
    </>
  )
}

/** The blockers of a void-preview, in Persian; empty when the order may be voided. */
export function voidBlockerTexts(preview: VoidPreview): string[] {
  return preview.blockers.map((b) => {
    const refusal = blockerRefusal(b)
    return refusal ? D.voidRefusal(refusal) : b.code
  })
}

/**
 * «باطل‌کردن سفارش»: for a sale entered by mistake (accounting-rules section 20). States exactly what the
 * void-preview says comes back and leaves the figures; a reason is required.
 */
export function VoidDialog({
  onConfirm,
  load,
  ...p
}: DialogProps & { load: PreviewLoad; onConfirm: (reason: string) => void }) {
  const [reason, setReason] = React.useState("")
  const inv = p.detail.order.invoice_number ?? ""
  const blockers = load.status === "ready" ? voidBlockerTexts(load.preview) : []
  return (
    <ConfirmShell
      open={p.open}
      onOpenChange={(o) => {
        if (!o) setReason("")
        p.onOpenChange(o)
      }}
      mobile={p.mobile}
      busy={p.busy}
      icon={Eraser}
      title={D.voidTitle(inv)}
      subtitle={D.voidSubtitle}
      confirmLabel={D.voidOrder}
      confirmIcon={Eraser}
      confirmDisabled={load.status !== "ready" || blockers.length > 0 || !reason.trim()}
      onConfirm={() => onConfirm(reason.trim())}
      width={580}
    >
      <WhichAction>{D.voidFirstLine}</WhichAction>
      {load.status === "loading" && <p className="text-[13px] text-text-3">{D.voidLoading}</p>}
      {load.status === "error" && <PreviewError error={load.error} fallback={D.voidPreviewFailed} onRetry={load.retry} />}
      {load.status === "ready" &&
        (blockers.length > 0 ? (
          blockers.map((text) => (
            <InlineMessage key={text} severity="error">
              {text}
            </InlineMessage>
          ))
        ) : (
          <>
            <VoidEffects preview={load.preview} />
            <ReasonField
              id="void-reason"
              label={D.voidReasonLabel}
              placeholder={D.voidReasonPlaceholder}
              help={D.voidReasonHelp}
              value={reason}
              onChange={setReason}
              mobile={p.mobile}
            />
          </>
        ))}
      <Irreversible />
    </ConfirmShell>
  )
}

/** The payment day picked in a dialog: shown as given, never after the store's today. */
export type PaidDatePick = {
  value: string
  /** The store's calendar day (settings.timezone). */
  today: string
  onChange: (iso: string) => void
  /** The server refused the day (closed month, future…), in Persian. */
  error: string | null
}

function PaidDateBlock({ pick, mobile }: { pick: PaidDatePick; mobile: boolean }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor="dlg-paid-date">{D.paidDateLabel}</Label>
      <DateField
        id="dlg-paid-date"
        value={pick.value}
        today={pick.today}
        onChange={pick.onChange}
        todayLabel={D.today}
        mobile={mobile}
      />
      {pick.error ? <InlineMessage severity="error">{pick.error}</InlineMessage> : <Help>{D.paidDateHelp}</Help>}
    </div>
  )
}

/**
 * Leaving DRAFT commits stock for the first time: say so before doing it.
 * Into PAID / COMPLETED it is also the payment, so it asks for the payment day.
 */
export function CommitConfirm({
  target,
  onConfirm,
  paid,
  ...p
}: Omit<DialogProps, "catalog" | "timeZone"> & { target: string; onConfirm: () => void; paid: PaidDatePick | null }) {
  const name = statusName(target)
  return (
    <ConfirmShell
      open={p.open}
      onOpenChange={p.onOpenChange}
      mobile={p.mobile}
      busy={p.busy}
      danger={false}
      icon={PackageCheck}
      title={D.commitTitle(name)}
      confirmLabel={D.commitConfirm(name)}
      onConfirm={onConfirm}
      width={480}
    >
      <p className="text-[13px] leading-[22px] text-text-2">{D.commitBody}</p>
      {paid && <PaidDateBlock pick={paid} mobile={p.mobile} />}
    </ConfirmShell>
  )
}

/** COMPLETED → PAID: a completion marked by mistake (not sent). The status only; nothing else changes. */
export function BackToPaidConfirm({
  onConfirm,
  ...p
}: Omit<DialogProps, "catalog" | "timeZone"> & { onConfirm: () => void }) {
  return (
    <ConfirmShell
      open={p.open}
      onOpenChange={p.onOpenChange}
      mobile={p.mobile}
      busy={p.busy}
      danger={false}
      icon={Undo2}
      title={D.backTitle(p.detail.order.invoice_number ?? "")}
      confirmLabel={D.backConfirm}
      onConfirm={onConfirm}
      width={480}
    >
      <p className="text-[13px] leading-[22px] text-text-2">{D.backBody}</p>
      <p className="text-[13px] leading-[22px] text-text-3">{D.backNext}</p>
    </ConfirmShell>
  )
}

/** PENDING → PAID / COMPLETED: the order becomes paid; ask for the payment day (default the store's today). */
export function PaidConfirm({
  target,
  onConfirm,
  paid,
  ...p
}: Omit<DialogProps, "catalog" | "timeZone"> & { target: string; onConfirm: () => void; paid: PaidDatePick }) {
  const name = statusName(target)
  return (
    <ConfirmShell
      open={p.open}
      onOpenChange={p.onOpenChange}
      mobile={p.mobile}
      busy={p.busy}
      danger={false}
      icon={CalendarCheck}
      title={D.paidTitle(name)}
      confirmLabel={D.paidConfirm(name)}
      onConfirm={onConfirm}
      width={480}
    >
      <p className="text-[13px] leading-[22px] text-text-2">{D.paidBody}</p>
      <PaidDateBlock pick={paid} mobile={p.mobile} />
    </ConfirmShell>
  )
}

/** «تغییر تاریخ پرداخت» for a paid order not yet in a settlement (PATCH /orders/{id}/paid-date). */
export function ChangePaidDateDialog({
  current,
  onConfirm,
  paid,
  ...p
}: Omit<DialogProps, "catalog" | "timeZone"> & { current: string; onConfirm: () => void; paid: PaidDatePick }) {
  return (
    <ConfirmShell
      open={p.open}
      onOpenChange={p.onOpenChange}
      mobile={p.mobile}
      busy={p.busy}
      danger={false}
      icon={CalendarCheck}
      title={D.changePaidTitle}
      confirmLabel={D.changePaidConfirm}
      confirmDisabled={paid.value === current}
      onConfirm={onConfirm}
      width={480}
    >
      <p className="text-[13px] leading-[22px] text-text-2">{D.changePaidBody}</p>
      <PaidDateBlock pick={paid} mobile={p.mobile} />
    </ConfirmShell>
  )
}
