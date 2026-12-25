"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { Eraser, Loader2 } from "lucide-react"
import { Money } from "@/components/common/money"
import { Toast } from "@/components/common/toast"
import { DrawerShell, SaveError, textInputClass } from "@/components/products/drawer-shell"
import { Alert, Btn, btnClass, cardClass, InlineMessage, Label } from "@/components/record-sale/primitives"
import { ApiError, getVoidPreview, voidOrder, type OrderDetail, type VoidPreview } from "@/lib/api"
import { blockerAsError, classifyConsignmentError } from "@/lib/consignment"
import { formatJalaliDateTime } from "@/lib/jalali"
import { cn } from "@/lib/utils"
import { codeOf, PaymentBadge } from "./bits"
import { C, errorText } from "./copy"
import { ChannelBadge, StatusBadge } from "@/components/common/status"
import { WriteBtn } from "@/components/common/write-only"

const refusalOf = (e: unknown): string | null =>
  e instanceof ApiError && e.status !== 0 && e.code ? errorText(classifyConsignmentError(e)) || null : null

/**
 * A consignment sale («فروش امانی», an order with channel CONSIGNMENT) in the order screen: the consignee, the items at the
 * price and cost frozen at the hand-over, what the consignee has paid of it, and the only action it takes, «برگرداندن
 * فروش» (a void). It has no status change, edit of amounts, cancel, refund, correction or invoice: the screen does not
 * offer them and the API refuses them (CONSIGNMENT_ORDER_LOCKED). Figures are the API's.
 */
export function ConsignmentOrderView({
  detail,
  timeZone,
  mobile,
  backHref,
  onChanged,
}: {
  detail: OrderDetail
  timeZone: string
  mobile: boolean
  backHref: string
  onChanged: (detail: OrderDetail) => void
}) {
  const o = detail.order
  const voided = o.status === "VOIDED"
  const [dialog, setDialog] = React.useState(false)
  const [toast, setToast] = React.useState<string | null>(null)
  const [preview, setPreview] = React.useState<{ key: string; preview: VoidPreview | null } | null>(null)
  const previewKey = `${o.id}|${o.status}`

  React.useEffect(() => {
    if (voided) return
    let cancelled = false
    getVoidPreview(o.id).then(
      (p) => !cancelled && setPreview({ key: previewKey, preview: p }),
      () => !cancelled && setPreview({ key: previewKey, preview: null })
    )
    return () => {
      cancelled = true
    }
  }, [o.id, voided, previewKey])

  const current = preview?.key === previewKey ? preview.preview : null
  const blockerTexts = (current?.blockers ?? []).map((b) => errorText(classifyConsignmentError(blockerAsError(b))) || b.code)
  const pay = o.consignment_payment
  const size = mobile ? "lg" : "md"

  return (
    <div className="flex flex-col gap-4">
      {voided && (
        <Alert tone="warn" icon="lock" title={C.voidedSale}>
          {o.void_reason}
        </Alert>
      )}
      <section className={cn(cardClass, "flex flex-col gap-3 p-4")}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-1.5">
            <h1 className="flex flex-wrap items-center gap-2 text-lg font-bold text-heading">
              <span dir="ltr" className="font-mono">
                {o.invoice_number}
              </span>
              <ChannelBadge channel={o.channel} />
              {voided ? <StatusBadge status="VOIDED" /> : pay && <PaymentBadge status={pay.status} />}
            </h1>
            <span className="flex flex-wrap items-center gap-x-3 text-xs text-text-3">
              {o.consignee_id != null ? (
                <Link href={`/consignment/view/?id=${o.consignee_id}`} className="font-semibold text-text-2 outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30">
                  {C.saleOfConsignee(o.customer_name ?? "")}
                </Link>
              ) : (
                <ItemName>{o.customer_name ?? ""}</ItemName>
              )}
              <span className="tabular-nums">{formatJalaliDateTime(o.order_date, timeZone)}</span>
            </span>
            {o.notes && <ItemName className="text-xs text-text-2">{o.notes}</ItemName>}
          </div>
          <div className={cn("flex flex-wrap gap-2", mobile && "w-full [&>*]:grow")}>
            {o.consignee_id != null && (
              <Link href={`/consignment/view/?id=${o.consignee_id}`} className={btnClass("outline", size)}>
                {C.consigneeLink}
              </Link>
            )}
            {!voided && (
              <WriteBtn size={size} disabled={current === null || blockerTexts.length > 0} onClick={() => setDialog(true)}>
                <Eraser className="size-4" />
                {C.undoSale}
              </WriteBtn>
            )}
            <Link href={backHref} className={btnClass("ghost", size)}>
              {C.back}
            </Link>
          </div>
        </div>
        {!voided && blockerTexts.length > 0 && (
          <InlineMessage severity="warn" icon="lock">
            <span>{blockerTexts.join(" ")}</span>
          </InlineMessage>
        )}
      </section>

      <section className={cn(cardClass, "overflow-hidden")}>
        <ul>
          {detail.items.map((i) => (
            <li key={`${i.product_id}-${i.consignment_line_id}`} className="flex flex-col gap-1.5 border-b border-border px-4 py-3 last:border-b-0">
              <div className="flex items-start justify-between gap-3">
                <ItemName className="text-sm font-bold">{i.product_name}</ItemName>
                <span className="shrink-0 text-[13px] font-bold">{C.units(i.quantity)}</span>
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-text-2">
                <span>
                  {C.formRetail} <Money value={i.list_unit_price} />
                </span>
                {i.discount_amount > 0 && (
                  <span>
                    {C.discountLabel} <Money value={i.discount_amount} />
                  </span>
                )}
                <span>
                  {C.itemCost} <Money value={i.unit_cost_at_time} />
                </span>
              </div>
            </li>
          ))}
        </ul>
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 border-t border-border bg-surface-2 px-4 py-3 text-[13px]">
          <dt className="text-text-3">{C.total}</dt>
          <dd className="text-end font-bold">
            <Money value={detail.customer_total} />
          </dd>
          {!voided && pay && (
            <>
              <dt className="text-text-3">{C.orderPaid}</dt>
              <dd className="text-end">
                <Money value={pay.paid} />
              </dd>
              <dt className="text-text-3">{C.orderOutstanding}</dt>
              <dd className="text-end">
                <Money value={pay.outstanding} />
              </dd>
            </>
          )}
          {!voided && detail.profit != null && (
            <>
              <dt className="text-text-3">{C.itemProfit}</dt>
              <dd className="text-end">
                <Money value={detail.profit} />
              </dd>
            </>
          )}
        </dl>
      </section>
      <p className="text-xs leading-[1.8] text-text-3">{C.lockedNote}</p>

      {dialog && (
        <UndoDialog
          orderId={o.id}
          mobile={mobile}
          onClose={() => setDialog(false)}
          onDone={(result) => {
            setDialog(false)
            setToast(C.undoToast)
            onChanged(result)
          }}
        />
      )}
      {toast && <Toast title={toast} onClose={() => setToast(null)} closeLabel={C.close} />}
    </div>
  )
}

/** «برگرداندن فروش»: a reason (required) and the server's void; the sale leaves the figures and the goods are out again. */
function UndoDialog({ orderId, mobile, onClose, onDone }: { orderId: number; mobile: boolean; onClose: () => void; onDone: (d: OrderDetail) => void }) {
  const [reason, setReason] = React.useState("")
  const [touched, setTouched] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [refusal, setRefusal] = React.useState<string | null>(null)
  const [saveError, setSaveError] = React.useState<{ message: string; code: string } | null>(null)
  const empty = reason.trim() === ""

  const submit = async () => {
    setTouched(true)
    if (busy || empty) return
    setBusy(true)
    setRefusal(null)
    setSaveError(null)
    try {
      onDone(await voidOrder(orderId, reason.trim()))
    } catch (e) {
      const text = refusalOf(e)
      if (text) setRefusal(text)
      else setSaveError(e instanceof ApiError ? { message: e.message, code: codeOf(e, "ORDERS") } : { message: String(e), code: "UNKNOWN" })
      setBusy(false)
    }
  }
  const close = () => {
    if (!busy) onClose()
  }

  return (
    <DrawerShell
      open
      onOpenChange={(o) => !o && close()}
      mobile={mobile}
      title={C.undoTitle}
      busy={busy}
      footer={
        <>
          <Btn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? "grow" : undefined} disabled={busy} aria-busy={busy || undefined} onClick={submit}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {C.undoConfirm}
          </Btn>
          <Btn size={mobile ? "lg" : "md"} disabled={busy} onClick={close}>
            {C.cancel}
          </Btn>
        </>
      }
    >
      <p className="text-[13px] leading-[1.8] text-text-2">{C.undoHelp}</p>
      {saveError && <SaveError {...saveError} />}
      {refusal && <Alert tone="err">{refusal}</Alert>}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="undo-reason">{C.undoReason}</Label>
        <input
          id="undo-reason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          aria-invalid={(touched && empty) || undefined}
          className={textInputClass(mobile, touched && empty)}
        />
        {touched && empty && <InlineMessage severity="error">{C.undoReasonRequired}</InlineMessage>}
      </div>
    </DrawerShell>
  )
}
