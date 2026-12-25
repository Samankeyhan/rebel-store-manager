"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { Loader2, Pencil, Printer, RotateCw, TriangleAlert, XCircle } from "lucide-react"
import { useIsMobile } from "@/hooks/use-mobile"
import { DateField } from "@/components/common/date-field"
import { Money } from "@/components/common/money"
import { Toast } from "@/components/common/toast"
import { DrawerShell, SaveError, textInputClass } from "@/components/products/drawer-shell"
import { usePageCrumb } from "@/components/top-bar-crumb"
import { Alert, Btn, btnClass, cardClass, InlineMessage, Label, MoneyInput } from "@/components/record-sale/primitives"
import {
  ApiError,
  cancelHandover,
  getHandover,
  getHandoverCancelPreview,
  handoverSheetUrl,
  updateHandover,
  type Handover,
  type HandoverCancelPreview,
  type HandoverUpdate,
} from "@/lib/api"
import { blockerAsError, bpsToPercentText, classifyConsignmentError } from "@/lib/consignment"
import { formatQuantity } from "@/lib/persian-numbers"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"
import { codeOf, dayText, StatTile, useStoreDay } from "./bits"
import { C, errorText } from "./copy"
import { WriteBtn } from "@/components/common/write-only"

type Load = { status: "loading" } | { status: "missing" } | { status: "error"; code: string } | { status: "ready"; handover: Handover }
type Dialog = "edit" | "cancel" | null

const refusalOf = (e: unknown): string | null =>
  e instanceof ApiError && e.status !== 0 && e.code ? errorText(classifyConsignmentError(e)) || null : null

/**
 * One hand-over («تحویل امانی»): its lines (price and cost frozen on the day, units made, sold, returned, still out), its
 * returns, and — while it is active — «ویرایش تحویل» (day, note, line prices) and «باطل‌کردن تحویل» (a reason; everything it
 * took comes back to stock). The cancel button says why it cannot be pressed, from the API's cancel preview.
 */
export function HandoverPage() {
  useCurrency()
  const mobile = useIsMobile()
  const params = useSearchParams()
  const raw = params.get("id") ?? ""
  const id = /^\d+$/.test(raw) ? Number(raw) : null
  const { today } = useStoreDay()

  const [load, setLoad] = React.useState<Load>({ status: "loading" })
  const [attempt, setAttempt] = React.useState(0)
  const [dialog, setDialog] = React.useState<Dialog>(null)
  const [toast, setToast] = React.useState<string | null>(null)
  const [cancelPreview, setCancelPreview] = React.useState<HandoverCancelPreview | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])

  React.useEffect(() => {
    if (id == null) return
    let cancelled = false
    getHandover(id).then(
      (handover) => !cancelled && setLoad({ status: "ready", handover }),
      (e: unknown) => {
        if (cancelled) return
        if (e instanceof ApiError && e.status === 404) setLoad({ status: "missing" })
        else setLoad({ status: "error", code: e instanceof ApiError && e.status > 0 ? (e.code ?? `HANDOVER_${e.status}`) : "NET_TIMEOUT" })
      }
    )
    return () => {
      cancelled = true
    }
  }, [id, attempt])
  const reload = () => setAttempt((a) => a + 1)

  const handover = load.status === "ready" ? load.handover : null
  const isActive = handover?.status === "ACTIVE"
  React.useEffect(() => {
    if (id == null || !isActive) return
    let cancelled = false
    getHandoverCancelPreview(id).then(
      (p) => !cancelled && setCancelPreview(p),
      () => !cancelled && setCancelPreview(null)
    )
    return () => {
      cancelled = true
    }
  }, [id, isActive, attempt])

  usePageCrumb(handover ? { parentHref: `/consignment/view/?id=${handover.consignee_id}`, parentLabel: handover.consignee_name, title: handover.consignment_number } : null)

  if (id == null || load.status === "missing") return <Gone mobile={mobile} onRetry={reload} />
  if (load.status === "loading") return <div aria-busy="true" aria-label={C.loadingAria} className="h-48 animate-pulse rounded-xl bg-surface-2" />
  if (load.status === "error") return <Gone mobile={mobile} onRetry={reload} code={load.code} />

  const h = load.handover
  const saved = (message: string) => {
    setDialog(null)
    setToast(message)
    reload()
  }
  const blockerTexts = (cancelPreview?.blockers ?? []).map((b) => errorText(classifyConsignmentError(blockerAsError(b))) || b.code)
  const size = mobile ? "lg" : "md"

  return (
    <div className="flex flex-col gap-4">
      {h.status === "CANCELLED" && (
        <Alert tone="warn" icon="lock" title={C.hoCancelled}>
          {C.hoCancelledBody(h.cancel_reason ?? "")}
        </Alert>
      )}
      <section className={cn(cardClass, "flex flex-col gap-3 p-4")}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-1">
            <h1 className="font-mono text-lg font-bold text-heading" dir="ltr">
              {h.consignment_number}
            </h1>
            <span className="flex flex-wrap items-center gap-x-3 text-xs text-text-3">
              <Link href={`/consignment/view/?id=${h.consignee_id}`} className="font-semibold text-text-2 outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30">
                <ItemName>{h.consignee_name}</ItemName>
              </Link>
              <span className="tabular-nums">{dayText(h.handover_day)}</span>
              <span>{C.hoDiscount(bpsToPercentText(h.discount_bps))}</span>
            </span>
            {h.notes && <ItemName className="text-xs text-text-2">{h.notes}</ItemName>}
          </div>
          <div className={cn("flex flex-wrap gap-2", mobile && "w-full [&>*]:grow")}>
            <a href={handoverSheetUrl(h.id)} className={btnClass("outline", size)}>
              <Printer className="size-4" />
              {C.hoPrint}
            </a>
            {isActive && (
              <>
                <WriteBtn size={size} onClick={() => setDialog("edit")}>
                  <Pencil className="size-4" />
                  {C.hoEdit}
                </WriteBtn>
                <WriteBtn size={size} disabled={blockerTexts.length > 0 || cancelPreview === null} onClick={() => setDialog("cancel")}>
                  <XCircle className="size-4" />
                  {C.hoCancel}
                </WriteBtn>
              </>
            )}
          </div>
        </div>
        {isActive && blockerTexts.length > 0 && (
          <InlineMessage severity="warn" icon="lock">
            <span>{blockerTexts.join(" ")}</span>
          </InlineMessage>
        )}
      </section>

      <div className={cn("grid gap-3", mobile ? "grid-cols-2" : "grid-cols-4")}>
        <StatTile label={C.hoUnits}>{C.units(h.units)}</StatTile>
        <StatTile label={C.hoOut}>{C.units(h.units_out)}</StatTile>
        <StatTile label={C.hoTotalPrice}>
          <Money value={h.total_price} />
        </StatTile>
        <StatTile label={C.hoTotalCost}>
          <Money value={h.total_cost} />
        </StatTile>
      </div>

      <section className={cn(cardClass, "overflow-hidden")}>
        <h2 className="border-b border-border px-4 py-3 text-[15px] font-bold text-heading">{C.hoLines}</h2>
        <ul>
          {h.lines.map((l) => (
            <li key={l.id} className="flex flex-col gap-1.5 border-b border-border px-4 py-3 last:border-b-0">
              <div className="flex items-start justify-between gap-3">
                <ItemName className="text-sm font-bold">{l.product_name}</ItemName>
                <span className="shrink-0 text-[13px] font-bold">{C.outOf(l.out, l.quantity)}</span>
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-text-2">
                <span>{C.soldReturned(l.sold, l.returned)}</span>
                {l.made_quantity > 0 && <span>{C.hoMade(l.made_quantity)}</span>}
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-text-3">
                <span>
                  {C.formRetail} <Money value={l.list_unit_price} />
                </span>
                <span>
                  {C.unitPriceLabel} <Money value={l.unit_price} />
                </span>
                <span>
                  {C.unitCostLabel} <Money value={l.unit_cost} />
                </span>
              </div>
            </li>
          ))}
        </ul>
      </section>

      {h.returns.length > 0 && (
        <section className={cn(cardClass, "overflow-hidden")}>
          <h2 className="border-b border-border px-4 py-3 text-[15px] font-bold text-heading">{C.hoReturns}</h2>
          <ul>
            {h.returns.map((r) => (
              <li key={r.id} className="flex items-start justify-between gap-3 border-b border-border px-4 py-3 text-[13px] last:border-b-0">
                <span className="flex min-w-0 flex-col gap-0.5">
                  <ItemName className="font-bold">{r.product_name}</ItemName>
                  <span className="text-xs text-text-3 tabular-nums [overflow-wrap:anywhere]">
                    {dayText(r.return_day)}
                    {r.notes ? ` · ${r.notes}` : ""}
                  </span>
                </span>
                <span className="shrink-0 font-bold">{C.returnedUnits(r.quantity)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {dialog === "edit" && <EditDialog handover={h} today={today()} mobile={mobile} onClose={() => setDialog(null)} onSaved={saved} />}
      {dialog === "cancel" && cancelPreview && <CancelDialog handover={h} preview={cancelPreview} mobile={mobile} onClose={() => setDialog(null)} onSaved={saved} />}
      {toast && <Toast title={toast} onClose={closeToast} closeLabel={C.close} />}
    </div>
  )
}

function EditDialog({ handover, today, mobile, onClose, onSaved }: { handover: Handover; today: string; mobile: boolean; onClose: () => void; onSaved: (m: string) => void }) {
  const [day, setDay] = React.useState(handover.handover_day)
  const [notes, setNotes] = React.useState(handover.notes ?? "")
  const [prices, setPrices] = React.useState<Record<number, number | null>>(() => Object.fromEntries(handover.lines.map((l) => [l.id, l.unit_price])))
  const [busy, setBusy] = React.useState(false)
  const [refusal, setRefusal] = React.useState<string | null>(null)
  const [saveError, setSaveError] = React.useState<{ message: string; code: string } | null>(null)

  const invalid = Object.values(prices).some((p) => p === null)
  const submit = async () => {
    if (busy || invalid) return
    const patch: HandoverUpdate = {}
    if (day !== handover.handover_day) patch.handover_date = day
    if ((notes.trim() || null) !== handover.notes) patch.notes = notes.trim() || null
    const changed = handover.lines.filter((l) => prices[l.id] !== l.unit_price)
    if (changed.length) patch.lines = changed.map((l) => ({ line_id: l.id, unit_price: prices[l.id] as number }))
    if (Object.keys(patch).length === 0) {
      onClose()
      return
    }
    setBusy(true)
    setRefusal(null)
    setSaveError(null)
    try {
      await updateHandover(handover.id, patch)
      onSaved(C.hoEditToast)
    } catch (e) {
      const text = refusalOf(e)
      if (text) setRefusal(text)
      else setSaveError(e instanceof ApiError ? { message: e.message, code: codeOf(e, "HANDOVER") } : { message: String(e), code: "UNKNOWN" })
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
      title={C.hoEditTitle}
      busy={busy}
      footer={
        <>
          <Btn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? "grow" : undefined} disabled={busy || invalid} aria-busy={busy || undefined} onClick={submit}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {C.save}
          </Btn>
          <Btn size={mobile ? "lg" : "md"} disabled={busy} onClick={close}>
            {C.cancel}
          </Btn>
        </>
      }
    >
      <p className="text-[13px] leading-[1.8] text-text-2">{C.hoEditHelp}</p>
      {saveError && <SaveError {...saveError} />}
      {refusal && <Alert tone="err">{refusal}</Alert>}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="he-day">{C.formDay}</Label>
        <DateField id="he-day" value={day} today={today} onChange={setDay} todayLabel={C.today} mobile={mobile} />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="he-notes" optional>
          {C.formNotes}
        </Label>
        <input id="he-notes" value={notes} onChange={(e) => setNotes(e.target.value)} className={textInputClass(mobile)} />
      </div>
      <section className="flex flex-col gap-3 rounded-[10px] border border-border p-3">
        {handover.lines.map((l) => (
          <div key={l.id} className="flex flex-col gap-1.5">
            <Label htmlFor={`he-price-${l.id}`}>
              {l.product_name} · {C.unitPriceLabel}
            </Label>
            <MoneyInput
              id={`he-price-${l.id}`}
              value={prices[l.id]}
              disabled={l.sold > 0}
              onValue={(v) => setPrices((p) => ({ ...p, [l.id]: v ?? null }))}
              tone={prices[l.id] === null ? "error" : null}
              className={mobile ? "h-11" : undefined}
            />
            {prices[l.id] === null && <InlineMessage severity="error">{C.priceInvalid}</InlineMessage>}
          </div>
        ))}
      </section>
    </DrawerShell>
  )
}

function CancelDialog({ handover, preview, mobile, onClose, onSaved }: { handover: Handover; preview: HandoverCancelPreview; mobile: boolean; onClose: () => void; onSaved: (m: string) => void }) {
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
      await cancelHandover(handover.id, reason.trim())
      onSaved(C.hoCancelToast)
    } catch (e) {
      const text = refusalOf(e)
      if (text) setRefusal(text)
      else setSaveError(e instanceof ApiError ? { message: e.message, code: codeOf(e, "HANDOVER") } : { message: String(e), code: "UNKNOWN" })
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
      title={C.hoCancelTitle}
      busy={busy}
      footer={
        <>
          <Btn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? "grow" : undefined} disabled={busy} aria-busy={busy || undefined} onClick={submit}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {C.hoCancelConfirm}
          </Btn>
          <Btn size={mobile ? "lg" : "md"} disabled={busy} onClick={close}>
            {C.cancel}
          </Btn>
        </>
      }
    >
      <p className="text-[13px] leading-[1.8] text-text-2">{C.hoCancelHelp}</p>
      {saveError && <SaveError {...saveError} />}
      {refusal && <Alert tone="err">{refusal}</Alert>}
      {(preview.products.length > 0 || preview.materials.length > 0) && (
        <section className="flex flex-col gap-1.5 rounded-[10px] bg-surface-2 px-4 py-3 text-[13px]">
          <b className="text-heading">{C.hoCancelPuts}</b>
          {preview.products.map((p) => (
            <span key={`p${p.item_id}`}>
              {p.name}: {C.returnedUnits(p.quantity)}
            </span>
          ))}
          {preview.materials.map((m) => (
            <span key={`m${m.item_id}`}>
              {m.name}: {formatQuantity(m.quantity)} {m.unit ?? ""}
            </span>
          ))}
        </section>
      )}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="hc-reason">{C.hoCancelReason}</Label>
        <input
          id="hc-reason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          aria-invalid={(touched && empty) || undefined}
          className={textInputClass(mobile, touched && empty)}
        />
        {touched && empty && <InlineMessage severity="error">{C.hoCancelReasonRequired}</InlineMessage>}
      </div>
    </DrawerShell>
  )
}

function Gone({ mobile, onRetry, code }: { mobile: boolean; onRetry: () => void; code?: string }) {
  return (
    <section role="alert" className={cardClass}>
      <div className={cn("flex flex-col items-center gap-2.5 px-6 text-center", mobile ? "py-12" : "py-[110px]")}>
        <div className="mb-1 flex size-14 items-center justify-center rounded-2xl bg-loss-soft text-loss">
          <TriangleAlert className="size-7" aria-hidden />
        </div>
        <div className="text-[15px] font-bold text-heading">{C.hoNotFoundTitle}</div>
        <div className="max-w-[420px] text-[13px] text-text-3">{C.notFoundBody}</div>
        <div className="mt-1.5 flex gap-2">
          <Btn size={mobile ? "lg" : "md"} onClick={onRetry}>
            <RotateCw className="size-4" />
            {C.retryLabel}
          </Btn>
          <Link href="/consignment/" className={btnClass("ghost", mobile ? "lg" : "md")}>
            {C.back}
          </Link>
        </div>
        {code && (
          <div className="text-xs text-text-3" dir="ltr">
            {code}
          </div>
        )}
      </div>
    </section>
  )
}
