"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { Handshake, Pencil, Plus, RotateCw, TriangleAlert, Undo2, Wallet } from "lucide-react"
import { useIsMobile } from "@/hooks/use-mobile"
import { Money } from "@/components/common/money"
import { Toast } from "@/components/common/toast"
import { usePageCrumb } from "@/components/top-bar-crumb"
import { METHOD_LABELS } from "@/components/purchases/copy"
import { Btn, btnClass, cardClass } from "@/components/record-sale/primitives"
import { ApiError, getConsignee, type ConsigneeDetail, type ConsigneePayment } from "@/lib/api"
import { bpsToPercentText } from "@/lib/consignment"
import { formatNumber, toPersianDigits } from "@/lib/persian-numbers"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"
import { dayText, PaymentBadge, StatTile, useStoreDay } from "./bits"
import { ConsigneeDrawer } from "./consignee-drawer"
import { C } from "./copy"
import { LinesDialog, PaymentDeleteDialog, PaymentDialog, PaymentEditDialog } from "./dialogs"
import { WriteBtn, WriteOnly } from "@/components/common/write-only"

type Load = { status: "loading" } | { status: "missing" } | { status: "error"; code: string } | { status: "ready"; detail: ConsigneeDetail }
type Tab = "out" | "sales" | "payments" | "returns" | "handovers"
type Dialog = { kind: "sale" | "return" | "payment" | "edit-consignee" } | { kind: "edit-payment"; payment: ConsigneePayment } | null

const orderHref = (id: number) => `/orders/view/?id=${id}`
const handoverHref = (id: number) => `/consignment/handover/?id=${id}`

/**
 * One consignee («امانت‌دار»): what it owes («بدهی امانی»), the goods still out (units, at cost and at price), and tabs for
 * the goods per hand-over line, the sales (with paid status), the payments, the returns and the hand-overs. The actions:
 * «تحویل امانی», «ثبت فروش امانی», «برگشت به انبار», «ثبت پرداخت». Every figure is the API's; the dialogs preview with the
 * server before saving.
 */
export function ConsigneePage() {
  useCurrency()
  const mobile = useIsMobile()
  const params = useSearchParams()
  const raw = params.get("id") ?? ""
  const id = /^\d+$/.test(raw) ? Number(raw) : null
  const { today } = useStoreDay()

  const [load, setLoad] = React.useState<Load>({ status: "loading" })
  const [attempt, setAttempt] = React.useState(0)
  const [tab, setTab] = React.useState<Tab>("out")
  const [dialog, setDialog] = React.useState<Dialog>(null)
  const [deleting, setDeleting] = React.useState<ConsigneePayment | null>(null)
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])

  React.useEffect(() => {
    if (id == null) return
    let cancelled = false
    getConsignee(id).then(
      (detail) => !cancelled && setLoad({ status: "ready", detail }),
      (e: unknown) => {
        if (cancelled) return
        if (e instanceof ApiError && e.status === 404) setLoad({ status: "missing" })
        else setLoad({ status: "error", code: e instanceof ApiError && e.status > 0 ? (e.code ?? `CONSIGNEE_${e.status}`) : "NET_TIMEOUT" })
      }
    )
    return () => {
      cancelled = true
    }
  }, [id, attempt])
  const reload = () => setAttempt((a) => a + 1)

  const detail = load.status === "ready" ? load.detail : null
  usePageCrumb(detail ? { parentHref: "/consignment/", parentLabel: C.crumbParent, title: detail.name } : null)

  if (id == null || load.status === "missing") return <Gone mobile={mobile} onRetry={reload} />
  if (load.status === "loading") return <div aria-busy="true" aria-label={C.loadingAria} className="h-48 animate-pulse rounded-xl bg-surface-2" />
  if (load.status === "error") return <Gone mobile={mobile} onRetry={reload} code={load.code} />

  const d = load.detail
  const saved = (message: string) => {
    setDialog(null)
    setToast(message)
    reload()
  }
  const hasOut = d.open_lines.length > 0
  const active = d.is_active === 1
  const tabs: { id: Tab; name: string; count: number }[] = [
    { id: "out", name: C.tabOut, count: d.open_lines.length },
    { id: "sales", name: C.tabSales, count: d.sales.length },
    { id: "payments", name: C.tabPayments, count: d.payments.length },
    { id: "returns", name: C.tabReturns, count: d.returns.length },
    { id: "handovers", name: C.tabHandovers, count: d.handovers.length },
  ]
  const size = mobile ? "lg" : "md"

  const header = (
    <section className={cn(cardClass, "flex flex-col gap-3 p-4")}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h1 className="flex items-center gap-2 text-lg font-bold text-heading">
            <ItemName>{d.name}</ItemName>
            {!active && <span className="shrink-0 rounded-full bg-surface-3 px-2 py-0.5 text-[11px] font-medium text-text-3">{C.inactive}</span>}
          </h1>
          <span className="flex flex-wrap items-center gap-x-3 text-xs text-text-3">
            <span>{C.discountOf(bpsToPercentText(d.default_discount_bps))}</span>
            {d.phone && (
              <span dir="ltr" className="tabular-nums">
                {toPersianDigits(d.phone)}
              </span>
            )}
          </span>
          {d.notes && <ItemName className="text-xs text-text-2">{d.notes}</ItemName>}
        </div>
        <WriteBtn variant="ghost" size="sm" aria-label={`${C.edit} — ${d.name}`} onClick={() => setDialog({ kind: "edit-consignee" })}>
          <Pencil className="size-4" />
          {C.edit}
        </WriteBtn>
      </div>
      <WriteOnly>
        <div className={cn("flex flex-wrap gap-2", mobile && "[&>*]:grow")}>
          {active ? (
            <Link href={`/consignment/new/?consignee=${d.id}`} className={btnClass("primary", size)}>
              <Handshake className="size-4" />
              {C.actionHandover}
            </Link>
          ) : null}
          <Btn size={size} disabled={!hasOut} onClick={() => setDialog({ kind: "sale" })}>
            <Plus className="size-4" />
            {C.actionSale}
          </Btn>
          <Btn size={size} disabled={!hasOut} onClick={() => setDialog({ kind: "return" })}>
            <Undo2 className="size-4 rtl:-scale-x-100" />
            {C.actionReturn}
          </Btn>
          <Btn size={size} disabled={d.owed <= 0} onClick={() => setDialog({ kind: "payment" })}>
            <Wallet className="size-4" />
            {C.actionPayment}
          </Btn>
        </div>
      </WriteOnly>
    </section>
  )

  const tiles = (
    <div className={cn("grid gap-3", mobile ? "grid-cols-2" : "grid-cols-4")}>
      <StatTile label={C.tileOwed} tone={d.owed > 0 ? "loss" : null}>
        <Money value={d.owed} />
      </StatTile>
      <StatTile label={C.tileOut}>{C.units(d.units_out)}</StatTile>
      <StatTile label={C.tileOutCost}>
        <Money value={d.value_out_cost} />
      </StatTile>
      <StatTile label={C.tileOutPrice}>
        <Money value={d.value_out_price} />
      </StatTile>
    </div>
  )

  const row = "flex flex-col gap-1.5 border-b border-border px-4 py-3 last:border-b-0"
  const empty = (text: string) => <p className="px-4 py-8 text-center text-[13px] text-text-3">{text}</p>

  let content: React.ReactNode
  if (tab === "out")
    content = d.open_lines.length === 0 ? empty(C.noOut) : (
      <ul>
        {d.open_lines.map((l) => (
          <li key={l.line_id} className={row}>
            <div className="flex items-start justify-between gap-3">
              <ItemName className="text-sm font-bold">{l.product_name}</ItemName>
              <span className="shrink-0 text-[13px] font-bold">{C.outOf(l.out, l.quantity)}</span>
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-text-3">
              <Link href={handoverHref(l.consignment_id)} className="outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30" dir="ltr">
                {C.handoverOn(l.consignment_number, dayText(l.handover_day))}
              </Link>
              <span>{C.soldReturned(l.sold, l.returned)}</span>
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
    )
  else if (tab === "sales")
    content = d.sales.length === 0 ? empty(C.noSales) : (
      <ul>
        {[...d.sales].reverse().map((s) => (
          <li key={s.order_id} className={cn(row, s.status === "VOIDED" && "opacity-70")}>
            <div className="flex items-center justify-between gap-3">
              <Link href={orderHref(s.order_id)} dir="ltr" className="font-mono text-[12.5px] font-semibold text-heading outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30">
                {s.invoice_number ?? `#${s.order_id}`}
              </Link>
              {s.status === "VOIDED" ? (
                <span className="rounded-full bg-surface-3 px-2.5 py-0.5 text-xs font-semibold text-text-3">{C.voidedSale}</span>
              ) : (
                <PaymentBadge status={s.payment_status} />
              )}
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-text-2">
              <span className="tabular-nums">{dayText(s.order_day)}</span>
              <span>{C.units(s.units)}</span>
              <span>
                {C.salesTotal} <Money value={s.total} className="font-bold" />
              </span>
              {s.status !== "VOIDED" && (
                <>
                  <span>
                    {C.paidLabel} <Money value={s.paid} />
                  </span>
                  <span>
                    {C.outstandingLabel} <Money value={s.outstanding} />
                  </span>
                </>
              )}
            </div>
          </li>
        ))}
      </ul>
    )
  else if (tab === "payments")
    content = d.payments.length === 0 ? empty(C.noPayments) : (
      <ul>
        {d.payments.map((p) => (
          <li key={p.id} className={row}>
            <div className="flex items-center justify-between gap-3">
              <Money value={p.amount} className="text-sm font-bold" />
              <span className="flex shrink-0 items-center gap-1">
                <WriteBtn variant="ghost" size="sm" className="size-9 px-0" aria-label={C.editPayment} onClick={() => setDialog({ kind: "edit-payment", payment: p })}>
                  <Pencil className="size-4" />
                </WriteBtn>
                <WriteBtn variant="ghost" size="sm" className="h-9 px-2 text-loss" onClick={() => setDeleting(p)}>
                  {C.deletePayment}
                </WriteBtn>
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-text-2">
              <span className="tabular-nums">{dayText(p.payment_day)}</span>
              <span>{METHOD_LABELS[p.method]}</span>
              {p.reference && (
                <span dir="ltr" className="font-mono">
                  {p.reference}
                </span>
              )}
            </div>
            <div className="text-xs text-text-3">
              {C.paysSales(p.allocations.map((a) => `${a.invoice_number ?? `#${a.order_id}`}`).join("، "))}
              {p.note ? ` · ${p.note}` : ""}
            </div>
          </li>
        ))}
      </ul>
    )
  else if (tab === "returns")
    content = d.returns.length === 0 ? empty(C.noReturns) : (
      <ul>
        {d.returns.map((r) => (
          <li key={r.id} className={row}>
            <div className="flex items-start justify-between gap-3">
              <ItemName className="text-sm font-bold">{r.product_name}</ItemName>
              <span className="shrink-0 text-[13px] font-bold">{C.returnedUnits(r.quantity)}</span>
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-text-3">
              <span className="tabular-nums">{dayText(r.return_day)}</span>
              <Link href={handoverHref(r.consignment_id)} dir="ltr" className="outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30">
                {r.consignment_number}
              </Link>
              {r.notes && <ItemName>{r.notes}</ItemName>}
            </div>
          </li>
        ))}
      </ul>
    )
  else
    content = d.handovers.length === 0 ? empty(C.noHandovers) : (
      <ul>
        {d.handovers.map((h) => (
          <li key={h.id} className={cn(row, h.status === "CANCELLED" && "opacity-70")}>
            <div className="flex items-center justify-between gap-3">
              <Link href={handoverHref(h.id)} dir="ltr" className="font-mono text-[12.5px] font-semibold text-heading outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30">
                {h.consignment_number}
              </Link>
              {h.status === "CANCELLED" && <span className="rounded-full bg-surface-3 px-2.5 py-0.5 text-xs font-semibold text-text-3">{C.hoCancelled}</span>}
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-text-2">
              <span className="tabular-nums">{dayText(h.handover_day)}</span>
              <span>{C.units(h.units)}</span>
              <span>
                {C.hoTotalPrice} <Money value={h.total_price} />
              </span>
              <span>{C.outOf(h.units_out, h.units)}</span>
            </div>
          </li>
        ))}
      </ul>
    )

  const tabBar = (
    <div role="tablist" className="flex gap-1 overflow-x-auto shadow-[inset_0_-1px_0_var(--border)]" aria-label={d.name}>
      {tabs.map((t) => {
        const on = tab === t.id
        return (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={on}
            onClick={() => setTab(t.id)}
            className={cn(
              "inline-flex h-11 shrink-0 cursor-pointer items-center gap-1.5 border-b-2 border-transparent px-3 text-[13.5px] font-semibold whitespace-nowrap text-text-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/30",
              on && "border-primary text-heading"
            )}
          >
            {t.name}
            <span className={cn("inline-flex h-[18px] min-w-5 items-center justify-center rounded-full px-1.5 text-[11px] tabular-nums", on ? "bg-red-soft text-primary" : "bg-surface-3 text-text-2")}>
              {formatNumber(t.count)}
            </span>
          </button>
        )
      })}
    </div>
  )

  return (
    <div className="flex flex-col gap-4">
      {header}
      {tiles}
      <section className={cn(cardClass, "overflow-hidden")}>
        <div className="px-2">{tabBar}</div>
        {content}
      </section>
      <p className="text-xs text-text-3">{C.ownerNote}</p>

      {dialog?.kind === "sale" && <LinesDialog kind="sale" consigneeId={d.id} lines={d.open_lines} today={today()} mobile={mobile} onClose={() => setDialog(null)} onSaved={saved} />}
      {dialog?.kind === "return" && <LinesDialog kind="return" consigneeId={d.id} lines={d.open_lines} today={today()} mobile={mobile} onClose={() => setDialog(null)} onSaved={saved} />}
      {dialog?.kind === "payment" && <PaymentDialog consigneeId={d.id} owed={d.owed} today={today()} mobile={mobile} onClose={() => setDialog(null)} onSaved={saved} />}
      {dialog?.kind === "edit-payment" && <PaymentEditDialog payment={dialog.payment} today={today()} mobile={mobile} onClose={() => setDialog(null)} onSaved={saved} />}
      {dialog?.kind === "edit-consignee" && (
        <ConsigneeDrawer
          open
          consignee={d}
          mobile={mobile}
          onClose={() => setDialog(null)}
          onSaved={(c) => saved(C.toastUpdated(c.name))}
          onGone={reload}
        />
      )}
      <PaymentDeleteDialog
        payment={deleting}
        onClose={() => setDeleting(null)}
        onDeleted={(message) => {
          setDeleting(null)
          setToast(message)
          reload()
        }}
      />
      {toast && <Toast title={toast} onClose={closeToast} closeLabel={C.close} />}
    </div>
  )
}

function Gone({ mobile, onRetry, code }: { mobile: boolean; onRetry: () => void; code?: string }) {
  return (
    <section role="alert" className={cardClass}>
      <div className={cn("flex flex-col items-center gap-2.5 px-6 text-center", mobile ? "py-12" : "py-[110px]")}>
        <div className="mb-1 flex size-14 items-center justify-center rounded-2xl bg-loss-soft text-loss">
          <TriangleAlert className="size-7" aria-hidden />
        </div>
        <div className="text-[15px] font-bold text-heading">{C.notFoundTitle}</div>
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
        {code && <div className="text-xs text-text-3" dir="ltr">{code}</div>}
      </div>
    </section>
  )
}
