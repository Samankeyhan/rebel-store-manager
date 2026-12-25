"use client"

// writes: opened only from components/awaiting/awaiting-page.tsx, components/awaiting/order-banner.tsx
import * as React from "react"
import { PackageCheck } from "lucide-react"
import { ConfirmShell } from "@/components/orders/detail/confirm-shell"
import { DateField } from "@/components/common/date-field"
import { Label } from "@/components/record-sale/primitives"
import { ApiError, fulfilOrders, previewFulfil, type FulfilPreview, type FulfilResult } from "@/lib/api"
import { blockerAsError, fulfilBody, fulfilRefusal } from "@/lib/awaiting"
import { formatMoney } from "@/lib/money"
import { cn } from "@/lib/utils"
import { A, refusalText } from "./copy"

type PreviewLoad =
  | { status: "loading" }
  | { status: "failed" }
  | { status: "ready"; preview: FulfilPreview }

/**
 * «ساخت و ارسال» review (accounting-rules section 25): the figures come from the real commit rolled back
 * (`POST /orders/fulfil-preview`), so what is announced is exactly what is written. Several orders are taken oldest first
 * in one call, all or nothing; a refusal (still short, a closed day…) is told in Persian and nothing changes.
 */
export function FulfilDialog({
  open,
  onOpenChange,
  orders,
  today,
  mobile,
  onDone,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** The orders to fulfil, in the list's order (oldest first). */
  orders: { id: number; invoice_number: string | null }[]
  /** The store's calendar day ("YYYY-MM-DD"). */
  today: string
  mobile: boolean
  onDone: (result: FulfilResult) => void
}) {
  const [day, setDay] = React.useState(today)
  const [load, setLoad] = React.useState<PreviewLoad>({ status: "loading" })
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const idsKey = orders.map((o) => o.id).join(",")
  // The day is sent only when it differs from today: the server's default is now (what the dialog showed).
  const dayParam = day === today ? null : day

  // A new set of orders or a new day asks again (state reset while rendering, not in an effect).
  const askKey = open ? `${idsKey}|${dayParam ?? ""}` : null
  const [askedKey, setAskedKey] = React.useState<string | null>(null)
  if (askKey !== null && askedKey !== askKey) {
    setAskedKey(askKey)
    setLoad({ status: "loading" })
  }
  // Each time the dialog opens it starts on today with no old message.
  const [wasOpen, setWasOpen] = React.useState(false)
  if (open && !wasOpen) {
    setWasOpen(true)
    setDay(today)
    setError(null)
  } else if (!open && wasOpen) {
    setWasOpen(false)
  }

  React.useEffect(() => {
    if (askKey === null) return
    let cancelled = false
    previewFulfil(fulfilBody(orders, dayParam)).then(
      (preview) => !cancelled && setLoad({ status: "ready", preview }),
      () => !cancelled && setLoad({ status: "failed" })
    )
    return () => {
      cancelled = true
    }
    // `orders` and the day are read through askKey; a new list of the same ids does not ask again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [askKey])

  const blockers = load.status === "ready" ? load.preview.blockers : []
  const blockerTexts = blockers.map((b) =>
    refusalText(fulfilRefusal(blockerAsError({ code: b.code as string, details: (b.details ?? {}) as Record<string, unknown> })))
  )
  const confirm = async () => {
    if (busy || load.status !== "ready" || blockers.length > 0) return
    setBusy(true)
    setError(null)
    try {
      onDone(await fulfilOrders(fulfilBody(orders, dayParam)))
    } catch (e) {
      // STOCK_WANTED_BY_WAITING carries its own text (lib/refusal-text.ts): the user chose not to take the stock.
      const wanted = e instanceof ApiError && e.code === "STOCK_WANTED_BY_WAITING"
      setError(wanted ? e.message : e instanceof ApiError ? refusalText(fulfilRefusal(e)) : A.failedGeneric)
      // The stock or a status moved meanwhile: ask again so the review shows the truth.
      setLoad({ status: "loading" })
      previewFulfil(fulfilBody(orders, dayParam)).then(
        (preview) => setLoad({ status: "ready", preview }),
        () => setLoad({ status: "failed" })
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <ConfirmShell
      open={open}
      onOpenChange={onOpenChange}
      mobile={mobile}
      busy={busy}
      danger={false}
      icon={PackageCheck}
      title={A.dlgTitle(orders.length)}
      subtitle={A.dlgSubtitle}
      confirmLabel={A.dlgConfirm}
      confirmDisabled={load.status !== "ready" || blockers.length > 0}
      onConfirm={confirm}
      width={620}
    >
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="fulfil-day">{A.dlgDay}</Label>
        <DateField id="fulfil-day" value={day} today={today} onChange={setDay} todayLabel={A.dlgToday} mobile={mobile} />
        <p className="text-xs text-text-3">{A.dlgDayHelp}</p>
      </div>

      {error && (
        <p role="alert" className="rounded-lg border border-loss-border bg-loss-soft px-3 py-2 text-[13px] leading-[21px]">
          {error}
        </p>
      )}
      {load.status === "loading" && <p className="text-[13px] text-text-2">{A.dlgLoading}</p>}
      {load.status === "failed" && (
        <p role="alert" className="rounded-lg border border-loss-border bg-loss-soft px-3 py-2 text-[13px]">
          {A.failedGeneric}
        </p>
      )}
      {blockerTexts.map((text, i) => (
        <p key={i} role="alert" className="rounded-lg border border-loss-border bg-loss-soft px-3 py-2 text-[13px] leading-[21px]">
          {text}
        </p>
      ))}
      {load.status === "ready" &&
        load.preview.orders.map((o) => (
          <section key={o.order_id} className="flex flex-col gap-2 rounded-[10px] border border-border bg-surface-2 p-3">
            <h3 dir="ltr" className="text-start font-mono text-sm font-semibold text-heading">
              {o.invoice_number}
            </h3>
            <ul className="flex flex-col gap-1 text-[13px]">
              {o.lines.map((l) => (
                <li key={l.product_id} className="flex flex-col">
                  <b className="font-medium">{l.name}</b>
                  <span className="text-xs text-text-2 tabular-nums">{A.dlgFromStock(l.quantity, l.from_stock, l.to_make)}</span>
                </li>
              ))}
            </ul>
            {o.materials.length > 0 && (
              <div className="flex flex-col gap-1 text-xs text-text-2">
                <span className="font-semibold text-text-3">{A.dlgMaterials}</span>
                {o.materials.map((m) => (
                  <span key={`${m.material_id}:${m.reason}`} className="tabular-nums">
                    {A.dlgMaterialRow(m.name, m.quantity, m.unit)} (
                    {m.reason === "PACKAGING" ? A.dlgReasonPackaging : A.dlgReasonProduction})
                  </span>
                ))}
              </div>
            )}
            <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-[13px]">
              <Fig label={A.figTotal} value={o.customer_total} />
              <Fig label={A.figCogs} value={o.cogs} />
              <Fig label={A.figPackaging} value={o.packaging_cost} />
              <Fig label={A.figPostage} value={o.postage_cost} />
              <Fig label={A.figFee} value={o.transaction_fee} />
              <Fig label={A.figProfit} value={o.profit} bold />
            </dl>
          </section>
        ))}
      {load.status === "ready" && blockers.length === 0 && <p className="text-xs text-text-3">{A.dlgPreviewNote}</p>}
    </ConfirmShell>
  )
}

function Fig({ label, value, bold }: { label: string; value: number | null; bold?: boolean }) {
  return (
    <>
      <dt className="text-text-3">{label}</dt>
      <dd className={cn("text-end tabular-nums", bold && "font-bold", value != null && value < 0 && "text-loss")}>
        {value == null ? "—" : formatMoney(value)}
      </dd>
    </>
  )
}
