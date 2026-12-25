"use client"

// writes: opened only from components/consignment/consignee-page.tsx
import * as React from "react"
import { PreviewError } from "@/components/common/preview-error"
import { ItemName } from "@/components/common/item-name"
import { Loader2 } from "lucide-react"
import { ClosedDayWarning } from "@/components/common/closed-day-warning"
import { DateField } from "@/components/common/date-field"
import { Money } from "@/components/common/money"
import { ConfirmDeleteDialog } from "@/components/common/confirm-delete-dialog"
import { DrawerShell, SaveError, textInputClass } from "@/components/products/drawer-shell"
import { Alert, Btn, Help, InlineMessage, Label, MoneyInput } from "@/components/record-sale/primitives"
import {
  ApiError,
  createConsigneePayment,
  createConsigneeReturn,
  createConsigneeSale,
  deleteConsigneePayment,
  getConsigneeAllocationPreview,
  previewConsigneeReturn,
  previewConsigneeSale,
  updateConsigneePayment,
  type ConsigneeAllocation,
  type ConsigneePayment,
  type ConsigneePaymentUpdate,
  type ConsigneeReturnPreview,
  type OpenLine,
  type SalePreview,
  type SupplierPaymentMethod,
} from "@/lib/api"
import { blockerAsError, classifyConsignmentError, clampQuantity } from "@/lib/consignment"
import { formatMoney } from "@/lib/money"
import { cn } from "@/lib/utils"
import { codeOf, dayText, MethodPicker, QtyStepper } from "./bits"
import { C, errorText } from "./copy"

const PREVIEW_DELAY_MS = 350

const refusalOf = (e: unknown): string | null =>
  e instanceof ApiError && e.status !== 0 && e.code ? errorText(classifyConsignmentError(e)) || null : null

function Footer({ busy, mobile, save, onSave, onClose, disabled }: { busy: boolean; mobile: boolean; save: string; onSave: () => void; onClose: () => void; disabled?: boolean }) {
  return (
    <>
      <Btn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? "grow" : undefined} disabled={busy || disabled} aria-busy={busy || undefined} onClick={onSave}>
        {busy && <Loader2 className="size-4 animate-spin" />}
        {save}
      </Btn>
      <Btn size={mobile ? "lg" : "md"} disabled={busy} onClick={onClose}>
        {C.cancel}
      </Btn>
    </>
  )
}

// ----------------------------------------------------------------------------- sale and return of goods still out

type LineKind = "sale" | "return"

/**
 * «ثبت فروش امانی» and «برگشت به انبار»: the same picker over the goods still out (a count per hand-over line, never more than
 * what is out), a day and a note. The sale announces the revenue, COGS and profit it would book; the return announces the
 * stock and cost it would put back. Both come from the API's preview (the save's own checks, as `blockers`); nothing here
 * computes money. Mount it per opening.
 */
export function LinesDialog({
  kind,
  consigneeId,
  lines,
  today,
  mobile,
  onClose,
  onSaved,
}: {
  kind: LineKind
  consigneeId: number
  lines: OpenLine[]
  today: string
  mobile: boolean
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const sale = kind === "sale"
  const [qty, setQty] = React.useState<Record<number, number>>({})
  const [day, setDay] = React.useState(today)
  const [notes, setNotes] = React.useState("")
  const [busy, setBusy] = React.useState(false)
  const [refusal, setRefusal] = React.useState<string | null>(null)
  const [saveError, setSaveError] = React.useState<{ message: string; code: string } | null>(null)
  /** The preview answer for one request (its JSON key); an answer for an older request is ignored. */
  const [result, setResult] = React.useState<{ key: string; preview: SalePreview | ConsigneeReturnPreview | null; error?: unknown } | null>(null)
  const [attempt, setAttempt] = React.useState(0)

  const chosen = lines.filter((l) => (qty[l.line_id] ?? 0) > 0)
  const bodyKey = chosen.length ? JSON.stringify({ day, lines: chosen.map((l) => [l.line_id, qty[l.line_id]]) }) : ""

  React.useEffect(() => {
    if (!bodyKey) return
    const { day: d, lines: ls } = JSON.parse(bodyKey) as { day: string; lines: [number, number][] }
    const body = { [sale ? "sale_date" : "return_date"]: d, lines: ls.map(([id, q]) => ({ consignment_line_id: id, quantity: q })) }
    let cancelled = false
    const timer = window.setTimeout(() => {
      const request = sale ? previewConsigneeSale(consigneeId, body) : previewConsigneeReturn(consigneeId, body)
      request.then(
        (p) => !cancelled && setResult({ key: bodyKey, preview: p }),
        (error: unknown) => !cancelled && setResult({ key: bodyKey, preview: null, error })
      )
    }, PREVIEW_DELAY_MS)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [bodyKey, consigneeId, sale, attempt])

  const current = bodyKey && result?.key === bodyKey ? result : null
  const preview = current?.preview ?? null
  const previewFailed = current !== null && current.preview === null
  const salePreview = sale ? (preview as SalePreview | null) : null
  const returnPreview = sale ? null : (preview as ConsigneeReturnPreview | null)
  const blockers = bodyKey ? (preview?.blockers ?? []) : []
  const blockerTexts = blockers.map((b) => errorText(classifyConsignmentError(blockerAsError(b))) || b.code)
  const canSave = chosen.length > 0 && preview !== null && blockers.length === 0 && !busy

  const submit = async () => {
    if (!canSave) return
    setBusy(true)
    setRefusal(null)
    setSaveError(null)
    const request = chosen.map((l) => ({ consignment_line_id: l.line_id, quantity: qty[l.line_id] }))
    try {
      if (sale) {
        const made = await createConsigneeSale(consigneeId, { sale_date: day, notes: notes.trim() || null, lines: request })
        onSaved(C.saleToast(made.order.invoice_number ?? `#${made.order.id}`))
      } else {
        await createConsigneeReturn(consigneeId, { return_date: day, notes: notes.trim() || null, lines: request })
        onSaved(C.returnToast)
      }
    } catch (e) {
      const text = refusalOf(e)
      if (text) setRefusal(text)
      else setSaveError(e instanceof ApiError ? { message: e.message, code: codeOf(e, sale ? "CONSIGNMENT_SALE" : "CONSIGNMENT_RETURN") } : { message: String(e), code: "UNKNOWN" })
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
      title={sale ? C.saleTitle : C.returnTitle}
      busy={busy}
      footer={<Footer busy={busy} mobile={mobile} save={sale ? C.saleSave : C.returnSave} onSave={submit} onClose={close} disabled={!canSave} />}
    >
      <p className="text-[13px] leading-[1.8] text-text-2">{sale ? C.saleHelp : C.returnHelp}</p>
      {saveError && <SaveError {...saveError} />}
      {refusal && <Alert tone="err">{refusal}</Alert>}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="ld-day">{sale ? C.saleDay : C.returnDay}</Label>
        <DateField id="ld-day" value={day} today={today} onChange={setDay} todayLabel={C.today} mobile={mobile} />
        {sale && <ClosedDayWarning day={day} consignmentSale />}
      </div>
      <section className="flex flex-col rounded-[10px] border border-border px-3">
        <Help className="pt-3 pb-1">{C.pickLines}</Help>
        <ul className="flex flex-col">
          {lines.map((l) => {
            const value = qty[l.line_id] ?? 0
            const pl = sale ? salePreview?.lines.find((x) => x.line_id === l.line_id) : returnPreview?.lines.find((x) => x.line_id === l.line_id)
            return (
              <li key={l.line_id} className="flex flex-col gap-2 border-b border-border py-3 last:border-b-0">
                <div className="flex flex-col gap-0.5">
                  <ItemName className="text-[13.5px] font-bold">{l.product_name}</ItemName>
                  <span className="text-xs text-text-3">
                    {C.handoverOn(l.consignment_number, dayText(l.handover_day))} · {C.outOf(l.out, l.quantity)} · {C.unitPriceLabel} <Money value={l.unit_price} />
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <QtyStepper count={value} max={l.out} mobile={mobile} label={`${C.qty} — ${l.product_name}`} onValue={(n) => setQty((q) => ({ ...q, [l.line_id]: clampQuantity(n, l.out) }))} />
                  <Btn size="sm" className={mobile ? "h-11" : undefined} onClick={() => setQty((q) => ({ ...q, [l.line_id]: l.out }))} disabled={value === l.out}>
                    {C.all}
                  </Btn>
                  <Btn size="sm" className={mobile ? "h-11" : undefined} onClick={() => setQty((q) => ({ ...q, [l.line_id]: 0 }))} disabled={value === 0}>
                    {C.nothing}
                  </Btn>
                </div>
                {pl && "line_total" in pl && (
                  <span className="text-xs text-text-2">
                    <Money value={pl.line_total} />
                  </span>
                )}
                {pl && "stock_after" in pl && (
                  <span className="text-xs text-text-2">{C.returnStock(pl.stock_before, pl.stock_after)}</span>
                )}
              </li>
            )
          })}
        </ul>
      </section>
      {bodyKey === "" && <Help>{C.noLinesChosen}</Help>}
      {bodyKey !== "" && preview === null && !previewFailed && <Help>{C.previewLoading}</Help>}
      {previewFailed && <PreviewError error={current?.error} onRetry={() => { setResult(null); setAttempt((a) => a + 1) }} />}
      {sale && salePreview && bodyKey && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 rounded-[10px] bg-surface-2 px-4 py-3 text-[13px]">
          <dt className="text-text-3">{C.saleRevenue}</dt>
          <dd className="text-end font-bold">
            <Money value={salePreview.revenue} />
          </dd>
          <dt className="text-text-3">{C.saleCogs}</dt>
          <dd className="text-end">
            <Money value={salePreview.cogs} />
          </dd>
          <dt className="text-text-3">{C.saleProfit}</dt>
          <dd className="text-end">
            <Money value={salePreview.profit} />
          </dd>
          <Help className="col-span-2">{C.salePreviewNote}</Help>
        </dl>
      )}
      {blockerTexts.length > 0 && (
        <Alert tone="err">
          <ul className="flex flex-col gap-1">
            {blockerTexts.map((t, i) => (
              <li key={i}>{t}</li>
            ))}
          </ul>
        </Alert>
      )}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="ld-notes" optional>
          {sale ? C.saleNotes : C.returnNotes}
        </Label>
        <input id="ld-notes" value={notes} onChange={(e) => setNotes(e.target.value)} className={textInputClass(mobile)} />
      </div>
    </DrawerShell>
  )
}

// ----------------------------------------------------------------------------- payment

/**
 * «ثبت پرداخت»: money the consignee paid. The amount starts at everything owed; the split over the open sales (oldest first)
 * is the server's preview, shown before saving, and the save sends no allocations, so the server spreads it the same way.
 * Never more than is owed; a payment is cash, not P&L, not a settlement. Mount it per opening.
 */
export function PaymentDialog({
  consigneeId,
  owed,
  today,
  mobile,
  onClose,
  onSaved,
}: {
  consigneeId: number
  owed: number
  today: string
  mobile: boolean
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [amount, setAmount] = React.useState<number | null>(owed)
  const [date, setDate] = React.useState(today)
  const [method, setMethod] = React.useState<SupplierPaymentMethod>("CARD")
  const [reference, setReference] = React.useState("")
  const [note, setNote] = React.useState("")
  /** The split the server previewed for one amount; an answer for another amount is ignored. */
  const [planResult, setPlanResult] = React.useState<{ amount: number; plan: ConsigneeAllocation[] | null; error: string | null } | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [touched, setTouched] = React.useState(false)
  const [fieldError, setFieldError] = React.useState<{ field: "date" | "amount"; text: string } | null>(null)
  const [alert, setAlert] = React.useState<string | null>(null)
  const [saveError, setSaveError] = React.useState<{ message: string; code: string } | null>(null)

  React.useEffect(() => {
    if (amount === null || amount <= 0) return
    let cancelled = false
    const timer = window.setTimeout(() => {
      getConsigneeAllocationPreview(consigneeId, amount).then(
        (p) => !cancelled && setPlanResult({ amount, plan: p, error: null }),
        (e) => !cancelled && setPlanResult({ amount, plan: null, error: (e instanceof ApiError && refusalOf(e)) || C.errorBody })
      )
    }, PREVIEW_DELAY_MS)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [amount, consigneeId])

  const planNow = amount !== null && amount > 0 && planResult?.amount === amount ? planResult : null
  const plan = planNow?.plan ?? null
  const planError = planNow?.error ?? null
  const amountError = fieldError?.field === "amount" ? fieldError.text : touched && (amount === null || amount <= 0) ? C.payAmountRequired : planError

  const submit = async () => {
    setTouched(true)
    setFieldError(null)
    setAlert(null)
    setSaveError(null)
    if (busy || amount === null || amount <= 0 || planError) return
    setBusy(true)
    try {
      await createConsigneePayment({
        consignee_id: consigneeId,
        payment_date: date,
        amount,
        method,
        reference: reference.trim() || null,
        note: note.trim() || null,
      })
      onSaved(C.payToast)
    } catch (e) {
      const text = refusalOf(e)
      if (e instanceof ApiError && text) {
        const kind = classifyConsignmentError(e).kind
        if (kind === "payment_before_sale" || kind === "date_in_future") setFieldError({ field: "date", text })
        else if (kind === "payment_exceeds_balance" || kind === "amount_too_large") setFieldError({ field: "amount", text })
        else setAlert(text)
      } else {
        setSaveError(e instanceof ApiError ? { message: e.message, code: codeOf(e, "CONSIGNEE_PAYMENT") } : { message: String(e), code: "UNKNOWN" })
      }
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
      title={C.payTitle}
      busy={busy}
      footer={<Footer busy={busy} mobile={mobile} save={C.paySave} onSave={submit} onClose={close} />}
    >
      <p className="text-[13px] leading-[1.8] text-text-2">{C.payHelp}</p>
      {saveError && <SaveError {...saveError} />}
      {alert && <Alert tone="err">{alert}</Alert>}
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 rounded-[10px] bg-surface-2 px-4 py-3 text-[13px]">
        <dt className="text-text-3">{C.payOwed}</dt>
        <dd>
          <Money value={owed} className="font-bold" />
        </dd>
      </dl>
      <div className="grid grid-cols-2 gap-2">
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor="cp-amount">{C.payAmount}</Label>
          <MoneyInput
            id="cp-amount"
            value={amount}
            onValue={(v) => {
              setAmount(v ?? null)
              setFieldError(null)
            }}
            tone={amountError ? "error" : null}
            className={mobile ? "h-12" : undefined}
          />
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor="cp-date">{C.payDate}</Label>
          <DateField id="cp-date" value={date} today={today} onChange={(d) => { setDate(d); setFieldError(null) }} todayLabel={C.today} mobile={mobile} />
        </div>
      </div>
      {amountError && <InlineMessage severity="error">{amountError}</InlineMessage>}
      {fieldError?.field === "date" && <InlineMessage severity="error">{fieldError.text}</InlineMessage>}
      <div className="grid grid-cols-2 gap-2">
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor="cp-method">{C.payMethod}</Label>
          <MethodPicker id="cp-method" value={method} onChange={setMethod} mobile={mobile} />
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor="cp-ref" optional>
            {C.payReference}
          </Label>
          <input id="cp-ref" dir="ltr" value={reference} onChange={(e) => setReference(e.target.value)} className={textInputClass(mobile)} />
        </div>
      </div>
      <section className="flex flex-col gap-2 rounded-[10px] border border-border p-3">
        <h3 className="text-[13.5px] font-bold text-heading">{C.paySplit}</h3>
        {plan === null && !planError && amount !== null && amount > 0 && <Help>{C.paySplitLoading}</Help>}
        {plan?.map((a) => (
          <div key={a.order_id} className="flex items-baseline justify-between gap-2 text-[12.5px]">
            <span className="min-w-0 truncate font-semibold" dir="ltr">
              {a.invoice_number ?? `#${a.order_id}`} · {dayText(a.order_day)}
            </span>
            <span className="flex shrink-0 flex-col items-end">
              <Money value={a.amount} className="font-bold" />
              <span className="text-text-3">{C.paySplitOwes(formatMoney(a.outstanding))}</span>
            </span>
          </div>
        ))}
      </section>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="cp-note" optional>
          {C.payNote}
        </Label>
        <input id="cp-note" value={note} onChange={(e) => setNote(e.target.value)} className={textInputClass(mobile)} />
      </div>
    </DrawerShell>
  )
}

/** «ویرایش پرداخت»: day, method, reference and note only; sends only what changed. Mount it per opening. */
export function PaymentEditDialog({
  payment,
  today,
  mobile,
  onClose,
  onSaved,
}: {
  payment: ConsigneePayment
  today: string
  mobile: boolean
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [date, setDate] = React.useState(payment.payment_day)
  const [method, setMethod] = React.useState<SupplierPaymentMethod>(payment.method)
  const [reference, setReference] = React.useState(payment.reference ?? "")
  const [note, setNote] = React.useState(payment.note ?? "")
  const [busy, setBusy] = React.useState(false)
  const [dateError, setDateError] = React.useState<string | null>(null)
  const [alert, setAlert] = React.useState<string | null>(null)
  const [saveError, setSaveError] = React.useState<{ message: string; code: string } | null>(null)

  const submit = async () => {
    setDateError(null)
    setAlert(null)
    setSaveError(null)
    const patch: ConsigneePaymentUpdate = {}
    if (date !== payment.payment_day) patch.payment_date = date
    if (method !== payment.method) patch.method = method
    if ((reference.trim() || null) !== payment.reference) patch.reference = reference.trim() || null
    if ((note.trim() || null) !== payment.note) patch.note = note.trim() || null
    if (Object.keys(patch).length === 0) {
      onClose()
      return
    }
    setBusy(true)
    try {
      await updateConsigneePayment(payment.id, patch)
      onSaved(C.payEditToast)
    } catch (e) {
      const text = refusalOf(e)
      if (e instanceof ApiError && text) {
        const kind = classifyConsignmentError(e).kind
        if (kind === "payment_before_sale" || kind === "date_in_future") setDateError(text)
        else setAlert(text)
      } else {
        setSaveError(e instanceof ApiError ? { message: e.message, code: codeOf(e, "CONSIGNEE_PAYMENT") } : { message: String(e), code: "UNKNOWN" })
      }
      setBusy(false)
    }
  }
  const close = () => {
    if (!busy) onClose()
  }

  return (
    <DrawerShell open onOpenChange={(o) => !o && close()} mobile={mobile} title={C.payEditTitle} busy={busy} footer={<Footer busy={busy} mobile={mobile} save={C.save} onSave={submit} onClose={close} />}>
      <p className="text-[13px] leading-[1.8] text-text-2">{C.payEditHelp}</p>
      {saveError && <SaveError {...saveError} />}
      {alert && <Alert tone="err">{alert}</Alert>}
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 rounded-[10px] bg-surface-2 px-4 py-3 text-[13px]">
        <dt className="text-text-3">{C.payAmount}</dt>
        <dd>
          <Money value={payment.amount} className="font-bold" />
        </dd>
      </dl>
      <div className="grid grid-cols-2 gap-2">
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor="pe-date">{C.payDate}</Label>
          <DateField id="pe-date" value={date} today={today} onChange={(d) => { setDate(d); setDateError(null) }} todayLabel={C.today} mobile={mobile} />
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor="pe-method">{C.payMethod}</Label>
          <MethodPicker id="pe-method" value={method} onChange={setMethod} mobile={mobile} />
        </div>
      </div>
      {dateError && <InlineMessage severity="error">{dateError}</InlineMessage>}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="pe-ref" optional>
          {C.payReference}
        </Label>
        <input id="pe-ref" dir="ltr" value={reference} onChange={(e) => setReference(e.target.value)} className={cn(textInputClass(mobile))} />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="pe-note" optional>
          {C.payNote}
        </Label>
        <input id="pe-note" value={note} onChange={(e) => setNote(e.target.value)} className={textInputClass(mobile)} />
      </div>
    </DrawerShell>
  )
}

/** The confirmation before deleting a payment (the consignee then owes it again). */
export function PaymentDeleteDialog({
  payment,
  onClose,
  onDeleted,
}: {
  payment: ConsigneePayment | null
  onClose: () => void
  onDeleted: (message: string) => void
}) {
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [shown, setShown] = React.useState<ConsigneePayment | null>(null)
  if (payment && payment !== shown) {
    setShown(payment)
    setError(null)
  }
  const p = payment ?? shown
  if (!p) return null
  return (
    <ConfirmDeleteDialog
      open={payment !== null}
      title={C.payDeleteTitle}
      lines={[C.payDeleteLine(formatMoney(p.amount), dayText(p.payment_day))]}
      confirmLabel={C.payDeleteConfirm}
      busy={busy}
      error={error}
      onClose={onClose}
      onConfirm={async () => {
        setBusy(true)
        setError(null)
        try {
          await deleteConsigneePayment(p.id)
          onDeleted(C.payDeleteToast)
        } catch (e) {
          setError(e instanceof ApiError ? e.message : String(e))
        } finally {
          setBusy(false)
        }
      }}
    />
  )
}

